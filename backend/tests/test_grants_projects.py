"""Phase 4, batch A: advanced grants (G22) and project management / MEL (G23).

Covers business scenarios 3 (receiving a grant), 7 (donor report) and
8 (closing a grant and its project) end to end.
"""
from datetime import date
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, Currency, Donor, Grant, GrantStatus, JournalEntry, Project)
from tests.conftest import account_id, entry_payload

API = '/api/v1'
DAY = date(2026, 5, 10)


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


@pytest.fixture
def login(login):
    """One login per user for the whole test (the login endpoint is rate limited)."""
    cache = {}

    def _login(username='admin'):
        if username not in cache:
            cache[username] = login(username)
        return cache[username]
    return _login


@pytest.fixture
def books(app):
    accounts = [
        ('1121', 'Grants Receivable', AccountType.ASSET, False),
        ('2130', 'Refundable to Donors', AccountType.LIABILITY, False),
        ('3100', 'Unrestricted Net Assets', AccountType.EQUITY, False),
        ('3200', 'Restricted Net Assets', AccountType.EQUITY, False),
        ('4910', 'Released - with restrictions', AccountType.REVENUE, True),
        ('4920', 'Released - without restrictions', AccountType.REVENUE, False),
        ('5420', 'Travel', AccountType.EXPENSE, False),
        ('5310', 'Salaries', AccountType.EXPENSE, False),
    ]
    for code, name, kind, restricted in accounts:
        db.session.add(Account(code=code, name=name, account_type=kind, donor_restricted=restricted))
    Account.query.filter_by(code='4100').one().donor_restricted = True
    db.session.add(Donor(name='Water Fund'))
    db.session.commit()


@pytest.fixture
def grant(books):
    project = Project.query.filter_by(code='CC1-P001').one()
    item = Grant(grant_number='G-001', title='Clean water', donor_id=Donor.query.one().id, project_id=project.id,
                 amount=Decimal('1000'), currency_id=Currency.query.filter_by(code='USD').one().id,
                 start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status=GrantStatus.ACTIVE)
    db.session.add(item)
    db.session.commit()
    return item


@pytest.fixture
def bank(client, login, books):
    return _ok(client.post(f'{API}/treasury/bank-accounts', headers=login('manager'), json={
        'name': 'Main bank', 'account_id': account_id('1111')}), 201)


def _tb(client, headers):
    body = _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-12-31', headers=headers))
    return {a['account_code']: a for a in body['all_accounts']}


def _balance(row):
    return round(float(row['debit_amount']) - float(row['credit_amount']), 2) if row else 0.0


def _spend(client, login, amount, grant_id, debit='5410', on=DAY, expect=200, **extra):
    """Create, submit, approve and post an expense tagged with the grant.
    Returns the post response body (or the failing response body)."""
    accountant, manager = login('accountant'), login('manager')
    lines = [{'account_id': account_id(debit), 'debit_amount': amount, 'credit_amount': 0, 'grant_id': grant_id,
              **extra},
             {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': amount}]
    entry = _ok(client.post(f'{API}/journal-entries', headers=accountant, json=entry_payload(lines, on)), 201)
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=accountant))
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=manager))
    response = client.post(f"{API}/journal-entries/{entry['id']}/post", headers=manager)
    assert response.status_code == expect, response.get_json()
    return response.get_json()


def _tranche(client, headers, grant_id, amount, expected='2026-02-01'):
    return _ok(client.post(f'{API}/grants/{grant_id}/tranches', headers=headers,
                           json={'amount': amount, 'expected_date': expected}), 201)


# ============================================================== G22 funding

def test_tranches_post_receipts_to_the_ledger(client, login, grant, bank):
    manager = login('manager')
    first = _tranche(client, manager, grant.id, 600)
    second = _tranche(client, manager, grant.id, 400, '2026-07-01')
    # Tranches cannot exceed the grant
    assert client.post(f'{API}/grants/{grant.id}/tranches', headers=manager,
                       json={'amount': 1, 'expected_date': '2026-08-01'}).status_code == 400

    # The accountant cannot record receipts
    assert client.post(f"{API}/grants/tranches/{first['id']}/receive", headers=login('accountant'),
                       json={'bank_account_id': bank['id']}).status_code == 403
    received = _ok(client.post(f"{API}/grants/tranches/{first['id']}/receive", headers=manager,
                               json={'bank_account_id': bank['id'], 'received_date': '2026-02-03'}))
    assert received['status'] == 'received' and received['entry']['entry_number']
    entry = JournalEntry.query.filter_by(reference_number='TRN:G-001:1').one()
    assert entry.source == 'grant' and entry.is_posted
    assert all(line.grant_id == grant.id for line in entry.lines)

    tb = _tb(client, manager)
    assert _balance(tb['1111']) == 600 and _balance(tb['4100']) == -600
    # A received tranche cannot be received or cancelled again
    assert client.post(f"{API}/grants/tranches/{first['id']}/receive", headers=manager,
                       json={'bank_account_id': bank['id']}).status_code == 409
    assert client.post(f"{API}/grants/tranches/{first['id']}/cancel", headers=manager).status_code == 409
    listing = _ok(client.get(f'{API}/grants/{grant.id}/tranches', headers=login('auditor')))
    assert listing['received_total'] == 600 and len(listing['tranches']) == 2
    assert second['status'] == 'planned'


def test_on_award_grant_records_receivable_then_collects_it(client, login, grant, bank):
    manager = login('manager')
    _ok(client.put(f'{API}/grants/{grant.id}/terms', headers=manager, json={'revenue_recognition': 'on_award'}))
    tranche = _tranche(client, manager, grant.id, 1000)
    # Must be recognized before receipts
    assert client.post(f"{API}/grants/tranches/{tranche['id']}/receive", headers=manager,
                       json={'bank_account_id': bank['id']}).status_code == 409
    _ok(client.post(f'{API}/grants/{grant.id}/recognize', headers=manager, json={'date': '2026-01-05'}))
    assert client.post(f'{API}/grants/{grant.id}/recognize', headers=manager, json={}).status_code == 409
    _ok(client.post(f"{API}/grants/tranches/{tranche['id']}/receive", headers=manager,
                    json={'bank_account_id': bank['id'], 'amount': 700, 'received_date': '2026-02-01'}))
    tb = _tb(client, manager)
    assert _balance(tb['4100']) == -1000 and _balance(tb['1121']) == 300 and _balance(tb['1111']) == 700
    # Recognition method is fixed once funds are recorded
    assert client.put(f'{API}/grants/{grant.id}/terms', headers=manager,
                      json={'revenue_recognition': 'on_receipt'}).status_code == 409


# ============================================================== G22 donor rules

def test_donor_budget_categories_and_eligibility_rules_are_enforced(client, login, grant, bank):
    manager = login('manager')
    category = _ok(client.post(f'{API}/grants/{grant.id}/categories', headers=manager, json={
        'code': 'SUP', 'name': 'Supplies', 'budgeted_amount': 300, 'flexibility_pct': 10,
        'account_ids': [account_id('5410')]}), 201)
    # An account may belong to one category only
    assert client.post(f'{API}/grants/{grant.id}/categories', headers=manager, json={
        'code': 'X', 'name': 'Dup', 'budgeted_amount': 10, 'account_ids': [account_id('5410')]}).status_code == 400
    _ok(client.post(f'{API}/grants/{grant.id}/categories', headers=manager, json={
        'code': 'TRV', 'name': 'Travel', 'budgeted_amount': 200, 'account_ids': [account_id('5420')]}), 201)

    # Salaries are not in the donor budget
    refused = _spend(client, login, 50, grant.id, debit='5310', expect=409)
    assert 'not in the donor budget' in refused['message']

    # Donor-level rule: travel capped at 100 for all of the donor's grants
    _ok(client.post(f'{API}/grants/donor-rules', headers=manager, json={
        'donor_id': grant.donor_id, 'account_id': account_id('5420'), 'rule_type': 'max_amount', 'value': 100,
        'description': 'Travel cap'}), 201)
    _spend(client, login, 80, grant.id, debit='5420')
    capped = _spend(client, login, 30, grant.id, debit='5420', expect=409)
    assert 'Travel cap' in capped['message']

    # Category overspend beyond the flexibility: a warning in warn mode
    within = _spend(client, login, 320, grant.id)
    assert within['budget_warnings'] == []
    over = _spend(client, login, 20, grant.id)
    assert any('category SUP' in w['message'] for w in over['budget_warnings'])

    # not_allowed rule on a grant, then deactivated
    rule = _ok(client.post(f'{API}/grants/{grant.id}/rules', headers=manager, json={
        'account_id': account_id('5410'), 'rule_type': 'not_allowed', 'description': 'No supplies'}), 201)
    assert 'No supplies' in _spend(client, login, 5, grant.id, expect=409)['message']
    _ok(client.delete(f"{API}/grants/rules/{rule['id']}", headers=manager))
    _spend(client, login, 5, grant.id)

    report = _ok(client.get(f'{API}/grants/{grant.id}/categories', headers=manager))
    sup = next(r for r in report['report'] if r['code'] == 'SUP')
    assert sup['actual'] == 345 and sup['over_flexibility'] is True
    assert category['accounts'][0]['code'] == '5410'


# ============================================================== G22 release, report, closeout

def test_release_report_and_closeout_with_refund(client, login, grant, bank):
    manager = login('manager')
    tranche = _tranche(client, manager, grant.id, 1000)
    _ok(client.post(f"{API}/grants/tranches/{tranche['id']}/receive", headers=manager,
                    json={'bank_account_id': bank['id'], 'received_date': '2026-02-01'}))
    _ok(client.post(f'{API}/grants/{grant.id}/categories', headers=manager, json={
        'code': 'SUP', 'name': 'Supplies', 'budgeted_amount': 1000, 'account_ids': [account_id('5410')]}), 201)
    _spend(client, login, 400, grant.id)

    released = _ok(client.post(f'{API}/grants/{grant.id}/release', headers=manager, json={'as_of': '2026-06-30'}))
    assert released['amount'] == 400
    # Releasing again finds nothing new
    assert _ok(client.post(f'{API}/grants/{grant.id}/release', headers=manager,
                           json={'as_of': '2026-06-30'}))['amount'] == 0
    tb = _tb(client, manager)
    assert _balance(tb['4910']) == 400 and _balance(tb['4920']) == -400

    # Year-end closing sends restricted revenue to restricted net assets
    year = _ok(client.post(f'{API}/fiscal-years', headers=manager,
                           json={'name': 'FY2026', 'start_date': '2026-01-01', 'end_date': '2026-12-31'}), 201)
    preview = _ok(client.get(f"{API}/fiscal-years/{year['id']}/closing-preview", headers=manager))
    by_code = {l['account_code']: l for l in preview['lines']}
    assert by_code['3200']['credit_amount'] == 600  # 1000 received - 400 released
    assert '3100' not in by_code  # 400 released - 400 spent = 0
    assert preview['surplus'] == 600

    # Donor report matches the ledger
    report = _ok(client.get(f'{API}/grants/{grant.id}/financial-report?as_of=2026-12-31', headers=login('auditor')))
    assert report['ledger_check']['matches'] is True and report['ledger_check']['ledger_total_base'] == 400
    assert report['funds'] == {**report['funds'], 'received': 1000, 'spent': 400, 'balance': 600}
    assert report['categories'][0]['actual'] == 400
    csv = client.get(f'{API}/grants/{grant.id}/financial-report?format=csv', headers=manager)
    assert csv.status_code == 200 and b'Ledger check' in csv.data

    preview = _ok(client.get(f'{API}/grants/{grant.id}/closeout-preview?close_date=2026-12-31', headers=manager))
    assert preview['unspent_balance'] == 600 and preview['to_release'] == 0
    assert client.post(f'{API}/grants/{grant.id}/closeout', headers=login('accountant'),
                       json={'treatment': 'refund'}).status_code == 403
    assert client.post(f'{API}/grants/{grant.id}/closeout', headers=manager,
                       json={'treatment': 'keep'}).status_code == 400
    closed = _ok(client.post(f'{API}/grants/{grant.id}/closeout', headers=manager,
                             json={'treatment': 'refund', 'close_date': '2026-12-31', 'notes': 'Final'}))
    assert closed['unspent'] == 600 and closed['terms']['closed'] is True
    tb = _tb(client, manager)
    assert _balance(tb['2130']) == -600 and _balance(tb['4100']) == -400

    # A closed grant takes no postings and no changes
    assert 'closed' in _spend(client, login, 10, grant.id, expect=409)['message']
    assert client.post(f'{API}/grants/{grant.id}/tranches', headers=manager,
                       json={'amount': 1, 'expected_date': '2026-03-01'}).status_code == 409
    assert db.session.get(Grant, grant.id).status == GrantStatus.COMPLETED


def test_closeout_retain_writes_off_uncollected_award(client, login, grant, bank):
    manager = login('manager')
    _ok(client.put(f'{API}/grants/{grant.id}/terms', headers=manager, json={'revenue_recognition': 'on_award'}))
    _ok(client.post(f'{API}/grants/{grant.id}/recognize', headers=manager, json={'date': '2026-01-05'}))
    tranche = _tranche(client, manager, grant.id, 800)
    _tranche(client, manager, grant.id, 200, '2026-11-01')
    _ok(client.post(f"{API}/grants/tranches/{tranche['id']}/receive", headers=manager,
                    json={'bank_account_id': bank['id'], 'received_date': '2026-02-01'}))
    _spend(client, login, 500, grant.id)
    closed = _ok(client.post(f'{API}/grants/{grant.id}/closeout', headers=manager,
                             json={'treatment': 'retain', 'close_date': '2026-12-31'}))
    assert closed['unspent'] == 300 and closed['cancelled_tranches'] == [2]
    tb = _tb(client, manager)
    # 1000 recognized - 200 never received = 800 revenue; receivable cleared
    assert _balance(tb['4100']) == -800 and _balance(tb.get('1121')) == 0
    # 500 spent + 300 retained released to unrestricted
    assert _balance(tb['4920']) == -800 and _balance(tb['4910']) == 800


def test_closeout_refused_while_entries_await_review(client, login, grant):
    accountant = login('accountant')
    lines = [{'account_id': account_id('5410'), 'debit_amount': 10, 'credit_amount': 0, 'grant_id': grant.id},
             {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': 10}]
    _ok(client.post(f'{API}/journal-entries', headers=accountant, json=entry_payload(lines, DAY)), 201)
    refused = client.post(f'{API}/grants/{grant.id}/closeout', headers=login('manager'), json={'treatment': 'refund'})
    assert refused.status_code == 409 and 'unposted' in refused.get_json()['message']


# ============================================================== G23 projects and MEL

def test_work_plan_logframe_indicators_and_progress(client, login, grant):
    manager = login('manager')
    project = Project.query.filter_by(code='CC1-P001').one()
    base = f'{API}/projects/{project.id}'
    wells = _ok(client.post(f'{base}/activities', headers=manager, json={
        'code': 'A1', 'name': 'Drill wells', 'planned_budget': 600, 'start_date': '2026-01-01',
        'end_date': '2026-12-31', 'status': 'in_progress', 'progress_pct': 50}), 201)
    training = _ok(client.post(f'{base}/activities', headers=manager, json={
        'code': 'A2', 'name': 'Hygiene training', 'planned_budget': 400, 'progress_pct': 25}), 201)
    assert client.put(f"{API}/projects/activities/{wells['id']}", headers=manager,
                      json={'progress_pct': 120}).status_code == 400

    _spend(client, login, 300, grant.id, activity_id=wells['id'])
    _spend(client, login, 100, grant.id, activity_id=training['id'])

    goal = _ok(client.post(f'{base}/logframe', headers=manager, json={
        'level': 'goal', 'code': 'G', 'statement': 'Better health'}), 201)
    # An outcome needs a goal as parent, not nothing and not an outcome
    assert client.post(f'{base}/logframe', headers=manager, json={
        'level': 'outcome', 'code': 'O1', 'statement': 'x'}).status_code == 400
    outcome = _ok(client.post(f'{base}/logframe', headers=manager, json={
        'level': 'outcome', 'code': 'O1', 'statement': 'Safe water', 'parent_id': goal['id']}), 201)
    assert client.post(f'{base}/logframe', headers=manager, json={
        'level': 'activity', 'code': 'X', 'statement': 'x', 'parent_id': outcome['id']}).status_code == 400

    indicator = _ok(client.post(f'{base}/indicators', headers=manager, json={
        'code': 'I1', 'name': 'Households with safe water', 'baseline_value': 100, 'target_value': 300,
        'unit': 'households', 'logframe_item_id': outcome['id']}), 201)
    measured = _ok(client.post(f"{API}/projects/indicators/{indicator['id']}/measurements", headers=manager,
                               json={'measured_on': '2026-06-30', 'value': 200}), 201)
    assert measured['achievement_pct'] == 50.0
    # The accountant has no MEL rights
    assert client.post(f"{API}/projects/indicators/{indicator['id']}/measurements", headers=login('accountant'),
                       json={'measured_on': '2026-06-30', 'value': 250}).status_code == 403

    _ok(client.post(f'{base}/milestones', headers=manager, json={
        'name': 'First well', 'due_date': '2026-03-01', 'activity_id': wells['id'], 'status': 'achieved'}), 201)
    _ok(client.post(f'{base}/milestones', headers=manager, json={'name': 'Training done', 'due_date': '2026-02-01'}),
        201)

    progress = _ok(client.get(f'{base}/progress', headers=login('auditor')))
    rows = {a['code']: a for a in progress['activities']}
    assert rows['A1']['actual'] == 300 and rows['A1']['budget_burn_pct'] == 50.0
    assert rows['A2']['actual'] == 100
    summary = progress['summary']
    assert summary['planned_budget'] == 1000 and summary['actual_on_activities'] == 400
    assert summary['financial_progress_pct'] == 40.0
    assert summary['physical_progress_pct'] == 40.0  # (600*50 + 400*25) / 1000
    assert summary['milestones_achieved'] == 1 and summary['milestones_total'] == 2
    assert progress['indicators'][0]['latest_value'] == 200

    tree = _ok(client.get(f'{base}/logframe', headers=manager))['tree']
    assert tree[0]['code'] == 'G' and tree[0]['children'][0]['indicators'][0]['code'] == 'I1'

    funding = _ok(client.get(f'{base}/funding', headers=manager))
    assert funding['grants'][0]['spent_base'] == 400 and funding['total_spent_base'] == 400


def test_project_closure_requires_closed_grants_and_blocks_postings(client, login, grant, bank):
    manager = login('manager')
    project = Project.query.filter_by(code='CC1-P001').one()
    base = f'{API}/projects/{project.id}'
    check = _ok(client.get(f'{base}/closure-check', headers=manager))
    assert check['can_close'] is False and 'G-001' in check['blockers'][0]
    assert client.post(f'{base}/close', headers=manager).status_code == 409
    assert client.post(f'{base}/close', headers=login('accountant')).status_code == 403

    _ok(client.post(f'{API}/grants/{grant.id}/closeout', headers=manager, json={'treatment': 'refund'}))
    closed = _ok(client.post(f'{base}/close', headers=manager, json={'notes': 'Done'}))
    assert closed['status'] == 'closed'
    listed = _ok(client.get(base, headers=manager))
    assert (listed.get('project') or listed)['status'] == 'closed'

    # No postings to a closed project
    accountant = login('accountant')
    lines = [{'account_id': account_id('5410'), 'debit_amount': 5, 'credit_amount': 0, 'project_id': project.id},
             {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': 5}]
    entry = _ok(client.post(f'{API}/journal-entries', headers=accountant, json=entry_payload(lines, DAY)), 201)
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=accountant))
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=manager))
    refused = client.post(f"{API}/journal-entries/{entry['id']}/post", headers=manager)
    assert refused.status_code == 409 and 'closed' in refused.get_json()['message']
    assert client.post(f'{base}/activities', headers=manager, json={'code': 'Z', 'name': 'z'}).status_code == 409

    final = _ok(client.get(f'{base}/final-report', headers=manager))
    assert final['closure']['status'] == 'closed' and final['grants'][0]['closed'] is True

    assert client.post(f'{base}/reopen', headers=manager, json={}).status_code == 400
    assert _ok(client.post(f'{base}/reopen', headers=manager, json={'reason': 'Extension'}))['status'] == 'active'
