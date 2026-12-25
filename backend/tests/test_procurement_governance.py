"""Phase 4, batch B: procurement (G24) and organization structure / governance (G25)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, AuditLog, CostCenter, Currency, Donor, Grant, GrantStatus,
                    OrganizationSettings, Project, Role, Supplier, User)
from tests.conftest import account_id, entry_payload

API = '/api/v1'
TODAY = date.today()


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


@pytest.fixture
def login(login):
    cache = {}

    def _login(username='admin'):
        if username not in cache:
            cache[username] = login(username)
        return cache[username]
    return _login


@pytest.fixture
def books(app):
    db.session.add_all([
        Account(code='2110', name='Accounts Payable', account_type=AccountType.LIABILITY),
        Supplier(supplier_number='SUP0001', name='Pipes Ltd'),
        Supplier(supplier_number='SUP0002', name='Tanks Co'),
        Supplier(supplier_number='SUP0003', name='Taps Inc'),
        Donor(name='Water Fund'),
    ])
    settings = OrganizationSettings.query.first()
    settings.attachment_required_types = ''
    db.session.commit()


def _supplier(name):
    return Supplier.query.filter_by(name=name).one().id


# ============================================================== G24 procurement

@pytest.fixture
def grant(books):
    project = Project.query.filter_by(code='CC1-P001').one()
    item = Grant(grant_number='G-001', title='Water', donor_id=Donor.query.one().id, project_id=project.id,
                 amount=Decimal('10000'), currency_id=Currency.query.filter_by(code='USD').one().id,
                 start_date=TODAY - timedelta(days=30), end_date=TODAY + timedelta(days=300),
                 status=GrantStatus.ACTIVE)
    db.session.add(item)
    db.session.commit()
    return item


@pytest.fixture
def thresholds(client, login, grant):
    admin = login('admin')
    _ok(client.post(f'{API}/procurement/thresholds', headers=admin, json={
        'min_amount': 0, 'max_amount': 1000, 'method': 'direct', 'min_quotations': 1}), 201)
    _ok(client.post(f'{API}/procurement/thresholds', headers=admin, json={
        'min_amount': 1000, 'method': 'rfq', 'min_quotations': 3}), 201)
    # The donor is stricter: two quotations from 500
    _ok(client.post(f'{API}/procurement/thresholds', headers=admin, json={
        'donor_id': grant.donor_id, 'min_amount': 500, 'method': 'rfq', 'min_quotations': 2}), 201)


def _requisition(client, headers, price=50, quantity=10, grant_id=None):
    line = {'description': 'Water filters', 'quantity': quantity, 'estimated_unit_price': price,
            'account_id': account_id('5410')}
    if grant_id:
        line['grant_id'] = grant_id
    return _ok(client.post(f'{API}/procurement/requisitions', headers=headers, json={
        'lines': [line], 'justification': 'Filters for wells'}), 201)


def test_requisition_to_award_follows_donor_thresholds(client, login, thresholds, grant):
    accountant, manager, admin = login('accountant'), login('manager'), login('admin')
    # Without the grant: 500 is a direct purchase under the organization's rules
    plain = _requisition(client, accountant)
    assert _ok(client.get(f"{API}/procurement/requisitions/{plain['id']}/threshold", headers=manager))[
        'min_quotations'] == 1

    pr = _requisition(client, accountant, grant_id=grant.id)
    rule = _ok(client.get(f"{API}/procurement/requisitions/{pr['id']}/threshold", headers=manager))
    assert rule['method'] == 'rfq' and rule['min_quotations'] == 2

    base = f"{API}/procurement/requisitions/{pr['id']}"
    assert client.post(f'{base}/approve', headers=manager).status_code == 409  # not submitted
    _ok(client.post(f'{base}/submit', headers=accountant))
    assert client.post(f'{base}/approve', headers=accountant).status_code == 403
    assert client.post(f'{base}/reject', headers=manager, json={}).status_code == 400
    _ok(client.post(f'{base}/approve', headers=manager))

    # A direct order is refused: the donor wants two quotations
    refused = client.post(f'{base}/purchase-order', headers=manager, json={'supplier_id': _supplier('Pipes Ltd')})
    assert refused.status_code == 409 and 'quotations' in refused.get_json()['message']

    rfq = _ok(client.post(f'{base}/rfq', headers=manager, json={}), 201)
    assert rfq['min_quotations'] == 2 and rfq['method'] == 'rfq'
    line_id = _ok(client.get(base, headers=manager))['lines'][0]['id']

    def quote(supplier, price):
        return _ok(client.post(f"{API}/procurement/rfqs/{rfq['id']}/quotations", headers=manager, json={
            'supplier_id': _supplier(supplier), 'valid_until': (TODAY + timedelta(days=30)).isoformat(),
            'lines': [{'requisition_line_id': line_id, 'unit_price': price}]}), 201)

    pipes = quote('Pipes Ltd', 48)
    award = f"{API}/procurement/rfqs/{rfq['id']}/award"
    too_few = client.post(award, headers=manager, json={'quotation_id': pipes['id']})
    assert too_few.status_code == 409 and 'at least 2' in too_few.get_json()['message']
    tanks = quote('Tanks Co', 45)
    # The same supplier cannot quote twice
    assert client.post(f"{API}/procurement/rfqs/{rfq['id']}/quotations", headers=manager, json={
        'supplier_id': _supplier('Tanks Co'), 'lines': [{'requisition_line_id': line_id, 'unit_price': 1}]
    }).status_code == 409

    comparison = _ok(client.get(f"{API}/procurement/rfqs/{rfq['id']}/comparison", headers=manager))
    assert comparison['lowest_quotation_id'] == tanks['id'] and comparison['enough_quotations'] is True
    # Not the lowest: a justification is required
    assert client.post(award, headers=manager, json={'quotation_id': pipes['id']}).status_code == 400
    # The requester cannot award their own requisition
    assert client.post(award, headers=accountant, json={'quotation_id': tanks['id']}).status_code == 403
    awarded = _ok(client.post(award, headers=manager, json={
        'quotation_id': pipes['id'], 'justification': 'Faster delivery'}))
    po = awarded['purchase_order']
    assert po['total_amount'] == 480 and po['status'] == 'pending'
    detail = _ok(client.get(base, headers=manager))
    assert detail['status'] == 'ordered' and detail['purchase_orders'][0]['po_number'] == po['po_number']

    # The PO goes through approval by another user
    status_url = f"{API}/suppliers/purchase-orders/{po['id']}/status"
    assert client.put(status_url, headers=manager, json={'status': 'approved'}).status_code == 403
    _ok(client.put(status_url, headers=admin, json={'status': 'approved'}))


@pytest.fixture
def approved_po(client, login, books):
    manager, admin = login('manager'), login('admin')
    po = _ok(client.post(f'{API}/suppliers/purchase-orders', headers=manager, json={
        'supplier_id': _supplier('Pipes Ltd'), 'order_date': TODAY.isoformat(),
        'lines': [{'description': 'Filters', 'quantity': 10, 'unit_price': 48, 'account_id': account_id('5410')}]}),
        201)
    _ok(client.put(f"{API}/suppliers/purchase-orders/{po['id']}/status", headers=admin, json={'status': 'approved'}))
    detail = _ok(client.get(f"{API}/suppliers/purchase-orders/{po['id']}", headers=manager))
    return {'id': po['id'], 'line_id': detail['lines'][0]['id']}


def _invoice(client, headers, number, amount, po=None, quantity=None):
    line = {'account_id': account_id('5410'), 'amount': amount}
    body = {'supplier_id': _supplier('Pipes Ltd'), 'invoice_number': number, 'invoice_date': TODAY.isoformat(),
            'total_amount': amount, 'lines': [line]}
    if po:
        body['purchase_order_id'] = po['id']
        line['po_line_id'] = po['line_id']
        line['quantity'] = quantity
    return _ok(client.post(f'{API}/suppliers/invoices', headers=headers, json=body), 201)


def test_goods_receipt_and_three_way_match(client, login, approved_po):
    accountant, manager = login('accountant'), login('manager')
    receipts = f"{API}/procurement/purchase-orders/{approved_po['id']}/receipts"
    assert client.post(receipts, headers=accountant, json={'lines': []}).status_code == 403
    _ok(client.post(receipts, headers=manager, json={'lines': [
        {'po_line_id': approved_po['line_id'], 'quantity_received': 6, 'quantity_accepted': 5}]}), 201)
    over = client.post(receipts, headers=manager, json={'lines': [
        {'po_line_id': approved_po['line_id'], 'quantity_received': 6, 'quantity_accepted': 6}]})
    assert over.status_code == 409  # 5 + 6 accepted > 10 ordered
    matching = _ok(client.get(f"{API}/procurement/purchase-orders/{approved_po['id']}/matching", headers=manager))
    assert matching['status'] == 'partially_received'
    assert matching['lines'][0]['accepted'] == 5 and matching['lines'][0]['billable'] == 5

    settings = OrganizationSettings.query.first()
    _ok(client.put(f'{API}/organization/settings', headers=login('admin'),
                   json={'invoice_po_required_threshold': 100, 'match_tolerance_pct': 0}))
    db.session.refresh(settings)
    assert float(settings.invoice_po_required_threshold) == 100

    def approve(invoice):
        return client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=manager)

    no_po = approve(_invoice(client, accountant, 'INV-1', 300))
    assert no_po.status_code == 409 and 'purchase order' in no_po.get_json()['message']
    # Small invoices are below the policy threshold
    _ok(approve(_invoice(client, accountant, 'INV-2', 50)))

    too_many = approve(_invoice(client, accountant, 'INV-3', 288, approved_po, quantity=6))
    assert too_many.status_code == 409 and 'goods receipt' in too_many.get_json()['message']
    dearer = approve(_invoice(client, accountant, 'INV-4', 300, approved_po, quantity=5))
    assert dearer.status_code == 409 and 'unit price' in dearer.get_json()['message']
    _ok(approve(_invoice(client, accountant, 'INV-5', 240, approved_po, quantity=5)))
    # Everything accepted is now billed
    again = approve(_invoice(client, accountant, 'INV-6', 48, approved_po, quantity=1))
    assert again.status_code == 409
    matching = _ok(client.get(f"{API}/procurement/purchase-orders/{approved_po['id']}/matching", headers=manager))
    assert matching['lines'][0]['billed'] == 5


# ============================================================== G25 units and data scope

@pytest.fixture
def units(client, login, books):
    admin = login('admin')
    hq = _ok(client.post(f'{API}/governance/org-units', headers=admin,
                         json={'code': 'HQ', 'name': 'Head office', 'unit_type': 'office'}), 201)
    north = _ok(client.post(f'{API}/governance/org-units', headers=admin,
                            json={'code': 'N', 'name': 'North branch', 'unit_type': 'branch', 'parent_id': hq['id']}),
                201)
    south = _ok(client.post(f'{API}/governance/org-units', headers=admin,
                            json={'code': 'S', 'name': 'South branch', 'unit_type': 'branch', 'parent_id': hq['id']}),
                201)
    # No cycles
    assert client.put(f"{API}/governance/org-units/{hq['id']}", headers=admin,
                      json={'parent_id': north['id']}).status_code == 400
    north_project = Project.query.filter_by(code='CC1-P001').one()
    south_project = Project(code='CC1-P002', name='South water', cost_center_id=CostCenter.query.first().id)
    db.session.add(south_project)
    db.session.commit()
    _ok(client.put(f'{API}/governance/projects/{north_project.id}/org-unit', headers=admin,
                   json={'org_unit_id': north['id']}))
    _ok(client.put(f'{API}/governance/projects/{south_project.id}/org-unit', headers=admin,
                   json={'org_unit_id': south['id']}))
    return {'hq': hq, 'north': north, 'south': south, 'north_project': north_project.id,
            'south_project': south_project.id}


def test_unit_scoped_user_sees_only_their_unit(client, login, units):
    admin, accountant = login('admin'), login('accountant')
    user = User.query.filter_by(username='accountant').one()
    assert client.put(f'{API}/governance/users/{user.id}/scope', headers=admin,
                      json={'data_scope': 'unit', 'org_unit_id': None}).status_code == 400
    assert client.put(f'{API}/governance/users/{user.id}/scope', headers=accountant,
                      json={'data_scope': 'unit'}).status_code == 403

    # Entries on each project, prepared by the manager
    manager = login('manager')
    for project_id in (units['north_project'], units['south_project']):
        lines = [{'account_id': account_id('5410'), 'debit_amount': 10, 'credit_amount': 0, 'project_id': project_id},
                 {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': 10}]
        _ok(client.post(f'{API}/journal-entries', headers=manager, json=entry_payload(lines)), 201)
    before = _ok(client.get(f'{API}/journal-entries', headers=accountant))

    _ok(client.put(f'{API}/governance/users/{user.id}/scope', headers=admin,
                   json={'data_scope': 'unit', 'org_unit_id': units['north']['id']}))
    projects = _ok(client.get(f'{API}/projects', headers=accountant))
    listed = projects.get('projects') or projects.get('data') or []
    assert [p['id'] for p in listed] == [units['north_project']]
    assert client.get(f"{API}/projects/{units['south_project']}", headers=accountant).status_code == 404
    assert client.get(f"{API}/projects/{units['north_project']}", headers=accountant).status_code == 200

    entries = _ok(client.get(f'{API}/journal-entries', headers=accountant))
    key = 'journal_entries' if 'journal_entries' in entries else 'entries'
    assert len(entries[key]) == len(before[key]) - 1
    # Organization-wide statements need an organization-wide scope
    assert client.get(f'{API}/reports/trial-balance', headers=accountant).status_code == 403
    assert client.get(f'{API}/reports/trial-balance', headers=admin).status_code == 200

    # A user scoped to the head office sees the branches below it
    _ok(client.put(f'{API}/governance/users/{user.id}/scope', headers=admin,
                   json={'org_unit_id': units['hq']['id']}))
    projects = _ok(client.get(f'{API}/projects', headers=accountant))
    listed = projects.get('projects') or projects.get('data') or []
    assert {p['id'] for p in listed} == {units['north_project'], units['south_project']}


# ============================================================== G25 approval matrix and delegation

def _entry(client, headers, amount, project_id=None):
    extra = {'project_id': project_id} if project_id else {}
    lines = [{'account_id': account_id('5410'), 'debit_amount': amount, 'credit_amount': 0, **extra},
             {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': amount}]
    entry = _ok(client.post(f'{API}/journal-entries', headers=headers, json=entry_payload(lines)), 201)
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=headers))
    return entry


def test_approval_matrix_and_delegation(client, login, books):
    admin, manager, accountant = login('admin'), login('manager'), login('accountant')
    fm_role = Role.query.filter_by(name='Financial Manager').one()
    admin_user = User.query.filter_by(username='admin').one()
    rules = f'{API}/governance/approval-rules'
    assert client.post(rules, headers=manager, json={}).status_code == 403
    _ok(client.post(rules, headers=admin, json={'document_type': 'journal_entry', 'min_amount': 0,
                                                'max_amount': 1000, 'approver_role_id': fm_role.id}), 201)
    _ok(client.post(rules, headers=admin, json={'document_type': 'journal_entry', 'min_amount': 1000,
                                                'approver_user_id': admin_user.id,
                                                'description': 'Director'}), 201)
    assert client.post(rules, headers=admin, json={'document_type': 'journal_entry'}).status_code == 400

    small, large = _entry(client, accountant, 500), _entry(client, accountant, 5000)
    _ok(client.post(f"{API}/journal-entries/{small['id']}/approve", headers=manager))
    refused = client.post(f"{API}/journal-entries/{large['id']}/approve", headers=manager)
    assert refused.status_code == 403 and 'admin' in refused.get_json()['message']

    # The director delegates journal approvals to the manager for a week
    delegations = f'{API}/governance/delegations'
    assert client.post(delegations, headers=manager, json={
        'delegator_id': admin_user.id, 'delegate_id': admin_user.id}).status_code in (400, 403)
    assert client.post(delegations, headers=login('clerk'), json={}).status_code == 403
    manager_user = User.query.filter_by(username='manager').one()
    delegation = _ok(client.post(delegations, headers=admin, json={
        'delegate_id': manager_user.id, 'start_date': TODAY.isoformat(),
        'end_date': (TODAY + timedelta(days=7)).isoformat(), 'document_types': ['journal_entry'],
        'reason': 'Annual leave'}), 201)
    assert delegation['current'] is True
    authority = _ok(client.get(f'{API}/governance/my-authority', headers=manager))
    assert any(r['on_behalf_of'] == 'admin' for r in authority['delegated'])

    _ok(client.post(f"{API}/journal-entries/{large['id']}/approve", headers=manager))
    log = AuditLog.query.filter_by(table_name='journal_entries', record_id=large['id'], action='AUTHORIZE').one()
    assert '"on_behalf_of": %d' % admin_user.id in (log.new_values or '')

    # Never on behalf of the person who prepared the document
    by_admin = _entry(client, admin, 2000)
    assert client.post(f"{API}/journal-entries/{by_admin['id']}/approve", headers=manager).status_code == 403

    # Revoked: the manager is back to their own limit
    assert client.post(f"{delegations}/{delegation['id']}/revoke", headers=manager).status_code == 403
    _ok(client.post(f"{delegations}/{delegation['id']}/revoke", headers=admin))
    again = _entry(client, accountant, 3000)
    assert client.post(f"{API}/journal-entries/{again['id']}/approve", headers=manager).status_code == 403


def test_unit_specific_rules_take_precedence(client, login, units):
    admin, manager, accountant = login('admin'), login('manager'), login('accountant')
    fm_role = Role.query.filter_by(name='Financial Manager').one()
    admin_user = User.query.filter_by(username='admin').one()
    rules = f'{API}/governance/approval-rules'
    _ok(client.post(rules, headers=admin, json={'document_type': 'journal_entry', 'approver_role_id': fm_role.id}),
        201)
    # The North branch wants its own director for any amount
    _ok(client.post(rules, headers=admin, json={'document_type': 'journal_entry', 'org_unit_id': units['north']['id'],
                                                'approver_user_id': admin_user.id}), 201)
    south = _entry(client, accountant, 100, units['south_project'])
    north = _entry(client, accountant, 100, units['north_project'])
    _ok(client.post(f"{API}/journal-entries/{south['id']}/approve", headers=manager))
    assert client.post(f"{API}/journal-entries/{north['id']}/approve", headers=manager).status_code == 403
    _ok(client.post(f"{API}/journal-entries/{north['id']}/approve", headers=admin))
