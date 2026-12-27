# backend/tests/test_documents_treasury.py
"""Phase 3, batch B: line dimensions (G14), supplier invoices and payments in
the ledger (G17), treasury (G18), budget control (G19) and attachments (G26)."""
import io
from datetime import date
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, Budget, BudgetLine, Currency, Donor, Grant, JournalEntry,
                    OrganizationSettings, Project, ProjectActivity, Supplier)
from tests.conftest import account_id, entry_payload

API = '/api/v1'
DAY = date(2026, 5, 10)


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


def _settings():
    return OrganizationSettings.query.first()


@pytest.fixture
def books(app):
    db.session.add_all([
        Account(code='1112', name='Bank EUR', account_type=AccountType.ASSET),
        Account(code='1130', name='Staff Advances', account_type=AccountType.ASSET),
        Account(code='2110', name='Accounts Payable', account_type=AccountType.LIABILITY),
        Account(code='4400', name='FX Gain', account_type=AccountType.REVENUE),
        Account(code='5600', name='FX Loss', account_type=AccountType.EXPENSE),
        Account(code='5420', name='Travel', account_type=AccountType.EXPENSE),
        Supplier(supplier_number='SUP0001', name='Pipes Ltd'),
        Donor(name='Water Fund'),
    ])
    db.session.commit()


@pytest.fixture
def bank(client, login, books):
    return _ok(client.post(f'{API}/treasury/bank-accounts', headers=login('manager'), json={
        'name': 'Main bank', 'account_id': account_id('1111')}), 201)


def _attach(client, headers, entity_type, entity_id, name='doc.pdf'):
    return _ok(client.post(f'{API}/attachments', headers=headers, content_type='multipart/form-data', data={
        'entity_type': entity_type, 'entity_id': str(entity_id),
        'file': (io.BytesIO(b'%PDF-1.4 evidence'), name)}), 201)


def _invoice(client, headers, amount=1000, number='INV-1', **extra):
    supplier = Supplier.query.filter_by(name='Pipes Ltd').one()
    body = {'supplier_id': supplier.id, 'invoice_number': number, 'invoice_date': DAY.isoformat(),
            'total_amount': amount, 'lines': [{'account_id': account_id('5410'), 'amount': amount}]}
    body.update(extra)
    return _ok(client.post(f'{API}/suppliers/invoices', headers=headers, json=body), 201)


def _tb(client, headers, as_of='2026-12-31'):
    body = _ok(client.get(f'{API}/reports/trial-balance?as_of_date={as_of}', headers=headers))
    return {a['account_code']: a for a in body['all_accounts']}


# ============================================================== G17 accounts payable

def test_invoice_and_payment_post_to_the_ledger_and_ap_reconciles(client, login, bank):
    accountant, manager = login('accountant'), login('manager')
    invoice = _invoice(client, accountant, 1000)
    assert invoice['status'] == 'draft' and invoice['journal_entry'] is None

    # Preparer cannot approve; an attachment is required by default
    assert client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=accountant).status_code == 403
    refused = client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=manager)
    assert refused.status_code == 409 and 'Attach' in refused.get_json()['message']
    _attach(client, accountant, 'supplier_invoice', invoice['id'])
    approved = _ok(client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=manager))
    assert approved['status'] == 'pending' and approved['journal_entry'] is not None

    tb = _tb(client, manager)
    assert tb['5410']['debit_amount'] == 1000 and tb['2110']['credit_amount'] == 1000

    # Payment needs a bank account, then Dr AP / Cr bank
    url = f"{API}/suppliers/invoices/{invoice['id']}/payments"
    assert client.post(url, headers=manager, json={'payment_date': '2026-05-20', 'amount': 400}).status_code == 400
    paid = _ok(client.post(url, headers=manager, json={'payment_date': '2026-05-20', 'amount': 400,
                                                       'bank_account_id': bank['id']}), 201)
    assert paid['invoice']['status'] == 'partial' and paid['payment']['journal_entry_id']
    tb = _tb(client, manager)
    assert tb['2110']['credit_amount'] == 600 and tb['1111']['credit_amount'] == 400

    rec = _ok(client.get(f'{API}/suppliers/reconciliation/ap?as_of_date=2026-12-31', headers=manager))
    assert rec['ledger_balance'] == rec['open_invoices_balance'] == 600 and rec['reconciled'] is True


def test_foreign_invoice_payment_books_realized_fx(client, login, books):
    eur = Currency.query.filter_by(code='EUR').one()
    manager, accountant = login('manager'), login('accountant')
    eur_bank = _ok(client.post(f'{API}/treasury/bank-accounts', headers=manager, json={
        'name': 'EUR bank', 'account_id': account_id('1112'), 'currency_id': eur.id}), 201)
    _settings().attachment_required_types = ''
    db.session.commit()
    invoice = _invoice(client, accountant, 100, currency_id=eur.id, exchange_rate='1.1')
    _ok(client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=manager))
    _ok(client.post(f"{API}/suppliers/invoices/{invoice['id']}/payments", headers=manager, json={
        'payment_date': '2026-06-01', 'amount': 100, 'bank_account_id': eur_bank['id'],
        'exchange_rate': '1.2'}), 201)
    tb = _tb(client, manager)
    assert '2110' not in tb                      # AP fully relieved at the booked rate
    assert tb['5600']['debit_amount'] == 10      # paid 120 for a 110 liability
    assert tb['1112']['credit_amount'] == 120
    rec = _ok(client.get(f'{API}/suppliers/reconciliation/ap', headers=manager))
    assert rec['reconciled'] is True


# ============================================================== G14 dimensions

def test_grant_tagging_separates_two_grants_on_one_project(client, login, create_entry, books):
    project = Project.query.first()
    donor = Donor.query.first()
    grants = [Grant(grant_number=f'G{i}', title=f'Grant {i}', donor_id=donor.id, project_id=project.id,
                    amount=Decimal('5000'), currency_id=1, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
              for i in (1, 2)]
    db.session.add_all(grants)
    db.session.add(ProjectActivity(project_id=project.id, code='A1', name='Wells'))
    db.session.commit()
    activity = ProjectActivity.query.one()
    create_entry([{'account_id': account_id('5410'), 'debit_amount': 300, 'grant_id': grants[0].id,
                   'activity_id': activity.id},
                  {'account_id': account_id('1111'), 'credit_amount': 300}], DAY, post=True)
    manager = login('manager')
    first = _ok(client.get(f"{API}/grants/{grants[0].id}/utilization", headers=manager))
    second = _ok(client.get(f"{API}/grants/{grants[1].id}/utilization", headers=manager))
    assert first['utilization_summary']['utilized_amount'] == 300
    assert second['utilization_summary']['utilized_amount'] == 0
    line = JournalEntry.query.filter_by(is_posted=True).one().lines[0]
    assert line.project_id == project.id   # filled in from the grant


def test_dimension_rules(client, login, books):
    other = Project(code='P2', name='Other', cost_center_id=1)
    db.session.add(other)
    db.session.flush()
    db.session.add(ProjectActivity(project_id=other.id, code='X', name='x'))
    db.session.commit()
    activity = ProjectActivity.query.one()
    project = Project.query.filter_by(code='CC1-P001').one()
    response = client.post(f'{API}/journal-entries', headers=login(), json=entry_payload([
        {'account_id': account_id('5410'), 'debit_amount': 5, 'project_id': project.id, 'activity_id': activity.id},
        {'account_id': account_id('1111'), 'credit_amount': 5}], DAY))
    assert response.status_code == 400 and 'another project' in response.get_json()['message']


# ============================================================== G18 treasury

def test_payment_voucher_and_bank_reconciliation(client, login, bank):
    accountant, manager = login('accountant'), login('manager')
    _settings().attachment_required_types = ''
    db.session.commit()
    voucher = _ok(client.post(f'{API}/treasury/vouchers', headers=accountant, json={
        'voucher_type': 'payment', 'voucher_date': '2026-05-03', 'bank_account_id': bank['id'],
        'counterparty': 'Hotel', 'description': 'Workshop venue',
        'lines': [{'account_id': account_id('5420'), 'amount': 250}]}), 201)
    receipt = _ok(client.post(f'{API}/treasury/vouchers', headers=accountant, json={
        'voucher_type': 'receipt', 'voucher_date': '2026-05-02', 'bank_account_id': bank['id'],
        'description': 'Donation', 'lines': [{'account_id': account_id('4100'), 'amount': 1000}]}), 201)
    assert client.post(f"{API}/treasury/vouchers/{voucher['id']}/approve", headers=accountant).status_code == 403
    for v in (voucher, receipt):
        assert _ok(client.post(f"{API}/treasury/vouchers/{v['id']}/approve", headers=manager))['status'] == 'posted'

    statement = _ok(client.post(f"{API}/treasury/bank-accounts/{bank['id']}/statements", headers=manager, json={
        'statement_date': '2026-05-31', 'opening_balance': 0, 'closing_balance': 745, 'lines': [
            {'date': '2026-05-02', 'description': 'Donation', 'amount': 1000},
            {'date': '2026-05-05', 'description': 'Hotel', 'amount': -250},
            {'date': '2026-05-31', 'description': 'Bank fee', 'amount': -5}]}), 201)
    matched = _ok(client.post(f"{API}/treasury/statements/{statement['id']}/auto-match", headers=manager))
    assert matched['newly_matched'] == 2

    rec = _ok(client.get(f"{API}/treasury/bank-accounts/{bank['id']}/reconciliation?as_of_date=2026-05-31",
                         headers=manager))
    assert rec['ledger_balance'] == 750 and rec['statement_balance'] == 745
    assert [u['amount'] for u in rec['unmatched_statement_lines']] == [-5]
    assert rec['reconciled'] is True and rec['difference'] == 0   # explained by the unrecorded fee


def test_staff_advance_issue_settle_refund(client, login, bank):
    accountant, manager = login('accountant'), login('manager')
    _settings().attachment_required_types = ''
    db.session.commit()
    advance = _ok(client.post(f'{API}/treasury/advances', headers=accountant, json={
        'employee_name': 'Sara', 'purpose': 'Field visit', 'amount': 100, 'request_date': '2026-05-04',
        'bank_account_id': bank['id']}), 201)
    issued = _ok(client.post(f"{API}/treasury/advances/{advance['id']}/approve", headers=manager))
    assert issued['status'] == 'issued' and _tb(client, manager)['1130']['debit_amount'] == 100

    url = f"{API}/treasury/advances/{advance['id']}"
    assert client.post(f'{url}/settle', headers=accountant, json={
        'date': '2026-05-08', 'lines': [{'account_id': account_id('5420'), 'amount': 101}]}).status_code == 400
    settled = _ok(client.post(f'{url}/settle', headers=accountant, json={
        'date': '2026-05-08', 'lines': [{'account_id': account_id('5420'), 'amount': 70}]}))
    assert settled['status'] == 'partially_settled' and settled['open_amount'] == 30
    done = _ok(client.post(f'{url}/refund', headers=accountant, json={'date': '2026-05-09', 'amount': 30}))
    assert done['status'] == 'settled' and len(done['entries']) == 3
    tb = _tb(client, manager)
    assert '1130' not in tb and tb['5420']['debit_amount'] == 70 and tb['1111']['credit_amount'] == 70


# ============================================================== G19 budget control

@pytest.fixture
def approved_budget(app, books):
    budget = Budget(name='Ops 2026', budget_year=2026, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
                    total_budget=Decimal('1000'), status='approved', created_by=1)
    budget.lines.append(BudgetLine(account_id=account_id('5410'), budgeted_amount=Decimal('600')))
    budget.lines.append(BudgetLine(account_id=account_id('5420'), budgeted_amount=Decimal('400')))
    db.session.add(budget)
    db.session.commit()
    return budget


def test_commitments_and_blocking_overspend(client, login, create_entry, review_and_post, approved_budget):
    manager, admin = login('manager'), login()
    office = approved_budget.lines[0]
    supplier = Supplier.query.filter_by(name='Pipes Ltd').one()
    po = _ok(client.post(f'{API}/suppliers/purchase-orders', headers=manager, json={
        'supplier_id': supplier.id, 'order_date': '2026-04-01', 'lines': [
            {'description': 'Paper', 'quantity': 10, 'unit_price': 20, 'budget_line_id': office.id}]}), 201)
    # The preparer of a purchase order cannot approve it
    assert client.put(f"{API}/suppliers/purchase-orders/{po['id']}/status", headers=manager,
                      json={'status': 'approved'}).status_code == 403
    _ok(client.put(f"{API}/suppliers/purchase-orders/{po['id']}/status", headers=admin, json={'status': 'approved'}))
    availability = _ok(client.get(f'{API}/budgets/{approved_budget.id}/availability', headers=manager))
    line = next(l for l in availability['lines'] if l['budget_line_id'] == office.id)
    assert line['committed'] == 200 and line['available'] == 400

    # Warn (default): goes through with a warning
    entry = create_entry([{'account_id': account_id('5410'), 'debit_amount': 450, 'budget_line_id': office.id},
                          {'account_id': account_id('1111'), 'credit_amount': 450}], DAY, headers=admin)
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=admin))
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=manager))
    posted = _ok(client.post(f"{API}/journal-entries/{entry['id']}/post", headers=manager))
    assert posted['budget_warnings'] and posted['budget_warnings'][0]['shortfall'] == 50

    # Block: refused
    _settings().budget_control_mode = 'block'
    db.session.commit()
    blocked = create_entry([{'account_id': account_id('5410'), 'debit_amount': 1, 'budget_line_id': office.id},
                            {'account_id': account_id('1111'), 'credit_amount': 1}], DAY, headers=admin)
    _ok(client.post(f"{API}/journal-entries/{blocked['id']}/submit", headers=admin))
    _ok(client.post(f"{API}/journal-entries/{blocked['id']}/approve", headers=manager))
    response = client.post(f"{API}/journal-entries/{blocked['id']}/post", headers=manager)
    assert response.status_code == 409 and 'Over budget' in response.get_json()['message']


def test_budget_transfer_and_revision(client, login, create_entry, approved_budget):
    manager, admin = login('manager'), login()
    office, travel = approved_budget.lines
    create_entry([{'account_id': account_id('5420'), 'debit_amount': 350, 'budget_line_id': travel.id},
                  {'account_id': account_id('1111'), 'credit_amount': 350}], DAY, post=True)
    url = f'{API}/budgets/{approved_budget.id}'
    # Cannot move more than is free on the source line (400 - 350 spent = 50)
    assert client.post(f'{url}/transfers', headers=manager, json={
        'from_line_id': travel.id, 'to_line_id': office.id, 'amount': 60, 'reason': 'x'}).status_code == 409
    moved = _ok(client.post(f'{url}/transfers', headers=manager, json={
        'from_line_id': office.id, 'to_line_id': travel.id, 'amount': 100, 'reason': 'more travel'}), 201)
    assert moved['budget']['total_budget'] == 1000 and moved['budget']['version'] == 2

    revision = _ok(client.post(f'{url}/revisions', headers=manager, json={
        'reason': 'donor top-up', 'lines': [{'line_id': office.id, 'budgeted_amount': 900}]}), 201)
    assert client.post(f"{API}/budgets/revisions/{revision['id']}/approve", headers=manager).status_code == 403
    applied = _ok(client.post(f"{API}/budgets/revisions/{revision['id']}/approve", headers=admin))
    assert applied['budget']['total_budget'] == 1400 and applied['budget']['version'] == 3


# ============================================================== G26 attachments

def test_attachment_upload_list_download_and_lock(client, login, bank):
    accountant, manager = login('accountant'), login('manager')
    invoice = _invoice(client, accountant, 50)
    bad = client.post(f'{API}/attachments', headers=accountant, content_type='multipart/form-data', data={
        'entity_type': 'supplier_invoice', 'entity_id': str(invoice['id']),
        'file': (io.BytesIO(b'MZ'), 'virus.exe')})
    assert bad.status_code == 400
    attachment = _attach(client, accountant, 'supplier_invoice', invoice['id'], 'quote.pdf')
    listed = _ok(client.get(f"{API}/attachments?entity_type=supplier_invoice&entity_id={invoice['id']}",
                            headers=login('auditor')))
    assert listed['required'] is True and listed['attachments'][0]['filename'] == 'quote.pdf'
    download = client.get(f"{API}/attachments/{attachment['id']}/download", headers=manager)
    assert download.status_code == 200 and download.data == b'%PDF-1.4 evidence'
    download.close()

    _ok(client.post(f"{API}/suppliers/invoices/{invoice['id']}/approve", headers=manager))
    assert client.delete(f"{API}/attachments/{attachment['id']}", headers=manager).status_code == 409
