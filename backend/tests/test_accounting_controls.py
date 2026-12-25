# backend/tests/test_accounting_controls.py
"""Phase 3, batch A: account classification and statements (G03), base
currency amounts and revaluation (G16), periods and year-end close (G10),
maker-checker (G12)."""
from datetime import date
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, Currency, ExchangeRate, JournalEntry, JournalEntryLine,
                    OrganizationSettings)
from tests.conftest import account_id, balanced_lines, entry_payload

API = '/api/v1'
URL = f'{API}/journal-entries'


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


@pytest.fixture
def chart(app):
    """Accounts beyond the conftest seed: equipment, contra asset, second bank,
    payables, net assets, depreciation, FX gain/loss."""
    db.session.add_all([
        Account(code='1112', name='Bank - Projects', account_type=AccountType.ASSET),
        Account(code='1211', name='Equipment', account_type=AccountType.ASSET),
        Account(code='1220', name='Accumulated Depreciation', account_type=AccountType.ASSET, is_contra=True),
        Account(code='2110', name='Accounts Payable', account_type=AccountType.LIABILITY),
        Account(code='3100', name='Unrestricted Net Assets', account_type=AccountType.EQUITY),
        Account(code='4400', name='FX Gain', account_type=AccountType.REVENUE),
        Account(code='5220', name='Fundraising Events', account_type=AccountType.EXPENSE,
                functional_class='fundraising'),
        Account(code='5500', name='Depreciation Expense', account_type=AccountType.EXPENSE),
        Account(code='5600', name='FX Loss', account_type=AccountType.EXPENSE),
    ])
    db.session.commit()


def _settings():
    return OrganizationSettings.query.first()


# ============================================================== G03 statements

def test_balance_sheet_balances_with_contra_asset_and_overdraft(client, login, create_entry, chart):
    day = date(2026, 3, 15)
    create_entry(balanced_lines(1000, '1111', '3100'), day, post=True)   # opening net assets
    create_entry(balanced_lines(600, '1211', '1112'), day, post=True)    # equipment; 1112 overdrawn
    create_entry(balanced_lines(100, '5500', '1220'), day, post=True)    # depreciation (contra asset)
    create_entry(balanced_lines(300, '1111', '4100'), day, post=True)    # grant income, not yet closed

    body = _ok(client.get(f'{API}/reports/balance-sheet?as_of_date=2026-03-31', headers=login('auditor')))
    current = body['current_period']
    items = {i['account_code']: i['balance'] for section in (current['assets']['current_assets'],
                                                              current['assets']['non_current_assets'])
             for i in section}
    assert items['1220'] == -100       # contra asset reduces assets
    assert items['1112'] == -600       # overdraft is a negative asset, not a positive one
    assert current['assets']['total_assets'] == 1200
    assert current['equity']['change_in_net_assets'] == 200
    assert current['equity']['total_equity'] == 1200
    summary = body['financial_position_summary']
    assert summary['balance_check'] is True and summary['difference'] == 0
    assert body['report_info']['currency'] == 'USD'


def test_income_statement_uses_functional_class_and_base_currency_code(client, login, create_entry, chart):
    day = date(2026, 4, 1)
    create_entry(balanced_lines(80, '5220', '1111'), day, post=True)
    create_entry(balanced_lines(20, '5410', '1111'), day, post=True)
    # The organization's base currency drives the report currency, not a constant
    eur = Currency.query.filter_by(code='EUR').first()
    _settings().base_currency_id = eur.id
    db.session.commit()

    body = _ok(client.get(f'{API}/reports/income-statement?start_date=2026-01-01&end_date=2026-12-31',
                          headers=login('auditor')))
    by_function = body['current_period']['expenses']['by_function']
    assert by_function == {'program_services': 0, 'management_general': 20, 'fundraising': 80}
    assert body['report_info']['currency'] == 'EUR'


def test_account_classification_is_validated(client, login, chart):
    admin = login()
    created = _ok(client.post(f'{API}/accounts', headers=admin, json={
        'code': '1300', 'name': 'Long-term deposits', 'account_type': 'asset',
        'statement_classification': 'non_current_asset'}), 201)
    assert created['effective_classification'] == 'non_current_asset'
    assert client.post(f'{API}/accounts', headers=admin, json={
        'code': '1301', 'name': 'x', 'account_type': 'asset',
        'statement_classification': 'current_liability'}).status_code == 400
    assert client.post(f'{API}/accounts', headers=admin, json={
        'code': '4999', 'name': 'x', 'account_type': 'revenue', 'functional_class': 'program'}).status_code == 400
    contra = _ok(client.get(f"{API}/accounts/{account_id('1220')}", headers=admin))
    assert contra['effective_normal_balance'] == 'credit'


def test_header_accounts_take_no_postings(client, login, chart):
    header = Account.query.filter_by(code='1211').one()
    header.is_postable = False
    db.session.commit()
    response = client.post(URL, headers=login(), json=entry_payload(balanced_lines(10, '1211', '1111')))
    assert response.status_code == 400 and 'header account' in response.get_json()['message']


# ============================================================== G16 base amounts

def _eur():
    return Currency.query.filter_by(code='EUR').one()


def test_lines_store_base_amounts_and_reports_use_them(client, login, create_entry, chart):
    eur = _eur()
    entry = create_entry(balanced_lines(10.01, '5410', '1111'), date(2026, 5, 1), post=True,
                         currency_id=eur.id, exchange_rate=1.333333)
    assert [(l['base_debit'], l['base_credit']) for l in entry['lines']] == [(13.35, 0), (0, 13.35)]
    tb = _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-12-31', headers=login('auditor')))
    office = next(a for a in tb['all_accounts'] if a['account_code'] == '5410')
    assert office['debit_amount'] == 13.35 and tb['summary']['is_balanced']


def test_rounding_difference_is_absorbed(client, login, chart):
    eur = _eur()
    lines = [{'account_id': account_id('5410'), 'debit_amount': '0.01'},
             {'account_id': account_id('5220'), 'debit_amount': '0.01'},
             {'account_id': account_id('1111'), 'credit_amount': '0.02'}]
    entry = _ok(client.post(URL, headers=login(), json=entry_payload(
        lines, date(2026, 5, 1), currency_id=eur.id, exchange_rate='1.5')), 201)
    debits = sum(l['base_debit'] for l in entry['lines'])
    credits = sum(l['base_credit'] for l in entry['lines'])
    assert round(debits, 2) == round(credits, 2) == 0.04


def test_foreign_entry_needs_a_rate(client, login, chart):
    eur = _eur()
    payload = entry_payload(balanced_lines(10), date(2026, 5, 1), currency_id=eur.id)
    assert client.post(URL, headers=login(), json=payload).status_code == 400
    db.session.add(ExchangeRate(currency_id=eur.id, rate_date=date(2026, 4, 30), rate=Decimal('1.2')))
    db.session.commit()
    entry = _ok(client.post(URL, headers=login(), json=payload), 201)
    assert entry['exchange_rate'] == 1.2 and entry['base_total'] == 12


def test_revaluation_books_unrealized_gain(client, login, create_entry, chart):
    eur = _eur()
    create_entry(balanced_lines(100, '1112', '4100'), date(2026, 6, 1), post=True,
                 currency_id=eur.id, exchange_rate=1.1)
    manager = login('manager')
    preview = _ok(client.post(f'{API}/currencies/revaluation', headers=manager, json={
        'as_of_date': '2026-06-30', 'rates': {'EUR': 1.2}, 'dry_run': True}))
    assert preview['currencies'][0]['net_difference'] == 10
    assert JournalEntry.query.filter_by(source='revaluation').count() == 0

    result = _ok(client.post(f'{API}/currencies/revaluation', headers=manager, json={
        'as_of_date': '2026-06-30', 'rates': {'EUR': 1.2}}))
    assert result['currencies'][0]['entry'] is not None
    tb = {a['account_code']: a for a in
          _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-06-30', headers=manager))['all_accounts']}
    assert tb['1112']['debit_amount'] == 120     # 100 EUR at the new rate
    assert tb['4400']['credit_amount'] == 10     # unrealized gain
    # Running it again at the same rate changes nothing
    again = _ok(client.post(f'{API}/currencies/revaluation', headers=manager, json={
        'as_of_date': '2026-06-30', 'rates': {'EUR': 1.2}}))
    assert again['currencies'][0]['entry'] is None


# ============================================================== G10 periods

def _create_year(client, headers, name='FY2026', start='2026-01-01', end='2026-12-31'):
    return _ok(client.post(f'{API}/fiscal-years', headers=headers,
                           json={'name': name, 'start_date': start, 'end_date': end}), 201)


def test_fiscal_year_has_monthly_periods_and_no_overlap(client, login):
    manager = login('manager')
    year = _create_year(client, manager)
    assert len(year['periods']) == 12 and year['periods'][1]['end_date'] == '2026-02-28'
    assert client.post(f'{API}/fiscal-years', headers=manager, json={
        'name': 'X', 'start_date': '2026-06-01', 'end_date': '2027-05-31'}).status_code == 409
    assert client.post(f'{API}/fiscal-years', headers=login('accountant'), json={
        'name': 'FY2027', 'start_date': '2027-01-01', 'end_date': '2027-12-31'}).status_code == 403


def test_posting_respects_period_status(client, login, create_entry, review_and_post):
    manager, admin = login('manager'), login()
    year = _create_year(client, manager)
    march = year['periods'][2]
    _ok(client.post(f"{API}/fiscal-years/periods/{march['id']}/close", headers=manager))

    entry = create_entry(balanced_lines(50), date(2026, 3, 10), headers=admin)  # drafts are allowed
    _ok(client.post(f"{URL}/{entry['id']}/submit", headers=admin))
    _ok(client.post(f"{URL}/{entry['id']}/approve", headers=manager))
    refused = client.post(f"{URL}/{entry['id']}/post", headers=manager)
    assert refused.status_code == 409 and 'closed' in refused.get_json()['message']

    _ok(client.post(f"{API}/fiscal-years/periods/{march['id']}/reopen", headers=manager))
    _ok(client.post(f"{URL}/{entry['id']}/post", headers=manager))

    _ok(client.post(f"{API}/fiscal-years/periods/{march['id']}/lock", headers=manager))
    assert client.post(f"{API}/fiscal-years/periods/{march['id']}/reopen", headers=manager).status_code == 409
    # Reversals are postings too: not into a locked period
    reverse = client.post(f"{URL}/{entry['id']}/reverse", headers=manager,
                          json={'reason': 'x', 'reversal_date': '2026-03-20'})
    assert reverse.status_code == 409

    # Outside every fiscal year
    outside = create_entry(balanced_lines(5), date(2027, 2, 1), headers=admin)
    _ok(client.post(f"{URL}/{outside['id']}/submit", headers=admin))
    _ok(client.post(f"{URL}/{outside['id']}/approve", headers=manager))
    assert client.post(f"{URL}/{outside['id']}/post", headers=manager).status_code == 409


def test_year_end_close_moves_surplus_to_net_assets(client, login, create_entry, chart):
    manager, auditor = login('manager'), login('auditor')
    year = _create_year(client, manager)
    create_entry(balanced_lines(1000, '1111', '4100'), date(2026, 2, 1), post=True)
    create_entry(balanced_lines(400, '5410', '1111'), date(2026, 8, 1), post=True)
    pending = create_entry(balanced_lines(1), date(2026, 9, 1))

    blocked = client.post(f"{API}/fiscal-years/{year['id']}/close", headers=manager)
    assert blocked.status_code == 409 and 'draft' in blocked.get_json()['message']
    _ok(client.delete(f"{URL}/{pending['id']}", headers=login()))

    preview = _ok(client.get(f"{API}/fiscal-years/{year['id']}/closing-preview", headers=auditor))
    assert preview['surplus'] == 600
    closed = _ok(client.post(f"{API}/fiscal-years/{year['id']}/close", headers=manager))
    assert closed['status'] == 'closed' and all(p['status'] == 'locked' for p in closed['periods'])

    tb = {a['account_code']: a for a in
          _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-12-31', headers=auditor))['all_accounts']}
    assert '4100' not in tb and '5410' not in tb          # revenue and expense closed
    assert tb['3100']['credit_amount'] == 600              # surplus in net assets

    # The statement of activities still shows the year; budgets keep their actuals
    activities = _ok(client.get(f'{API}/reports/income-statement?start_date=2026-01-01&end_date=2026-12-31',
                                headers=auditor))
    assert activities['current_period']['net_income'] == 600
    sheet = _ok(client.get(f'{API}/reports/balance-sheet?as_of_date=2026-12-31', headers=auditor))
    assert sheet['current_period']['equity']['change_in_net_assets'] == 0
    assert sheet['financial_position_summary']['balance_check'] is True
    from services.actuals_service import actual_expenses
    assert actual_expenses(start_date=date(2026, 1, 1), end_date=date(2026, 12, 31)) == 400

    # Nothing more can be posted to the closed year, and it cannot be closed twice
    late = create_entry(balanced_lines(5), date(2026, 12, 31))
    _ok(client.post(f"{URL}/{late['id']}/submit", headers=login()))
    _ok(client.post(f"{URL}/{late['id']}/approve", headers=manager))
    assert client.post(f"{URL}/{late['id']}/post", headers=manager).status_code == 409
    assert client.post(f"{API}/fiscal-years/{year['id']}/close", headers=manager).status_code == 409


# ============================================================== G12 maker-checker

def test_preparer_cannot_approve_or_post_own_entry(client, login, create_entry):
    manager = login('manager')
    entry = create_entry(balanced_lines(10), headers=manager)
    _ok(client.post(f"{URL}/{entry['id']}/submit", headers=manager))
    assert client.post(f"{URL}/{entry['id']}/approve", headers=manager).status_code == 403
    assert client.post(f"{URL}/{entry['id']}/post", headers=manager).status_code == 403
    _ok(client.post(f"{URL}/{entry['id']}/approve", headers=login()))
    assert client.post(f"{URL}/{entry['id']}/post", headers=manager).status_code == 403
    posted = _ok(client.post(f"{URL}/{entry['id']}/post", headers=login()))['entry']
    assert posted['status'] == 'posted' and posted['approved_by_name'] == 'Admin Test'


def test_drafts_must_be_submitted_and_threshold_decides_approval(client, login, create_entry):
    accountant, manager = login('accountant'), login('manager')
    _settings().journal_approval_threshold = Decimal('1000')
    db.session.commit()

    small = create_entry(balanced_lines(500), headers=accountant)
    assert client.post(f"{URL}/{small['id']}/post", headers=manager).status_code == 400   # still a draft
    _ok(client.post(f"{URL}/{small['id']}/submit", headers=accountant))
    assert _ok(client.get(f"{URL}/{small['id']}", headers=manager))['requires_approval'] is False
    _ok(client.post(f"{URL}/{small['id']}/post", headers=manager))                         # below threshold

    large = create_entry(balanced_lines(1000), headers=accountant)
    _ok(client.post(f"{URL}/{large['id']}/submit", headers=accountant))
    refused = client.post(f"{URL}/{large['id']}/post", headers=manager)
    assert refused.status_code == 400 and 'approved' in refused.get_json()['message']
    _ok(client.post(f"{URL}/{large['id']}/approve", headers=manager))
    _ok(client.post(f"{URL}/{large['id']}/post", headers=manager))


def test_reject_returns_entry_to_draft_with_reason(client, login, create_entry):
    accountant, manager = login('accountant'), login('manager')
    entry = create_entry(balanced_lines(10), headers=accountant)
    _ok(client.post(f"{URL}/{entry['id']}/submit", headers=accountant))
    assert client.post(f"{URL}/{entry['id']}/reject", headers=manager, json={}).status_code == 400
    rejected = _ok(client.post(f"{URL}/{entry['id']}/reject", headers=manager,
                               json={'reason': 'attach the invoice'}))
    assert rejected['status'] == 'draft' and rejected['review_notes'] == 'attach the invoice'
    _ok(client.put(f"{URL}/{entry['id']}", headers=accountant, json=entry_payload(balanced_lines(12))))
    assert _ok(client.get(f"{URL}?status=draft", headers=manager))['total'] == 1


def test_segregation_can_be_switched_off_for_single_person_offices(client, login, create_entry):
    _settings().enforce_segregation_of_duties = False
    db.session.commit()
    admin = login()
    entry = create_entry(balanced_lines(10), headers=admin)
    _ok(client.post(f"{URL}/{entry['id']}/submit", headers=admin))
    _ok(client.post(f"{URL}/{entry['id']}/approve", headers=admin))
    _ok(client.post(f"{URL}/{entry['id']}/post", headers=admin))


def test_policies_are_editable_in_settings(client, login, chart):
    admin = login()
    _ok(client.put(f'{API}/organization/settings', headers=admin, json={
        'journal_approval_threshold': 2500, 'closing_account_code': '3100'}))
    policies = _ok(client.get(f'{API}/organization/settings', headers=admin))['accounting_policies']
    assert policies['journal_approval_threshold'] == 2500
    assert client.put(f'{API}/organization/settings', headers=admin,
                      json={'closing_account_code': '1111'}).status_code == 400
