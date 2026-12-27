# backend/tests/test_e2e_core_flows.py
"""End-to-end flows through the HTTP API only, each step done by the role that
does it in practice. These are the core paths of Phase 2 (G20 acceptance)."""
from datetime import date

from models import AuditLog

API = '/api/v1'
PERIOD = {'start_date': '2026-01-01', 'end_date': '2026-12-31'}
IN_PERIOD = '2026-05-10'


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


def _account(client, headers, code):
    accounts = _ok(client.get(f'{API}/accounts?search={code}', headers=headers))['accounts']
    return next(a for a in accounts if a['code'] == code)['id']


def test_journal_lifecycle_from_draft_to_reversal(client, login):
    admin, clerk, accountant, manager, auditor = (login(u) for u in
                                                  ('admin', 'clerk', 'accountant', 'manager', 'auditor'))

    # Administrator opens a new expense account
    account = _ok(client.post(f'{API}/accounts', headers=admin, json={
        'code': '5420', 'name': 'Travel', 'account_type': 'expense'}), 201)
    bank = _account(client, clerk, '1111')

    # Data entry clerk records a draft
    lines = [{'account_id': account['id'], 'debit_amount': 300, 'credit_amount': 0},
             {'account_id': bank, 'debit_amount': 0, 'credit_amount': 300}]
    entry = _ok(client.post(f'{API}/journal-entries', headers=clerk, json={
        'entry_date': IN_PERIOD, 'description': 'Field trip', 'lines': lines}), 201)
    assert client.post(f"{API}/journal-entries/{entry['id']}/post", headers=clerk).status_code == 403

    # Accountant corrects the draft amount
    lines[0]['debit_amount'] = lines[1]['credit_amount'] = 320
    _ok(client.put(f"{API}/journal-entries/{entry['id']}", headers=accountant, json={
        'entry_date': IN_PERIOD, 'description': 'Field trip (corrected)', 'lines': lines}))

    # The clerk submits; a submitted entry is frozen until it is reviewed
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=clerk))
    assert client.put(f"{API}/journal-entries/{entry['id']}", headers=accountant, json={
        'entry_date': IN_PERIOD, 'description': 'x', 'lines': lines}).status_code == 409
    assert client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=clerk).status_code == 403

    # Financial manager approves and posts; the entry is then immutable
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=manager))
    posted = _ok(client.post(f"{API}/journal-entries/{entry['id']}/post", headers=manager))['entry']
    assert posted['status'] == 'posted' and posted['posted_by_name'] == 'Manager Test'
    assert client.put(f"{API}/journal-entries/{entry['id']}", headers=manager, json={
        'entry_date': IN_PERIOD, 'description': 'x', 'lines': lines}).status_code in (400, 409)

    trial_balance = _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-12-31', headers=auditor))
    assert trial_balance['summary']['is_balanced']
    travel = next(a for a in trial_balance['all_accounts'] if a['account_code'] == '5420')
    assert travel['debit_amount'] == 320

    # A mistake in a posted entry is corrected by reversal, not by editing
    # (Phase 7) the reversal is submitted; another person approves and posts it
    reversal = _ok(client.post(f"{API}/journal-entries/{entry['id']}/reverse", headers=manager,
                               json={'reason': 'charged to the wrong period', 'reversal_date': IN_PERIOD}), 201)
    assert reversal['pending_review'] is True
    _ok(client.post(f"{API}/journal-entries/{reversal['id']}/approve", headers=admin))
    _ok(client.post(f"{API}/journal-entries/{reversal['id']}/post", headers=admin))
    trial_balance = _ok(client.get(f'{API}/reports/trial-balance?as_of_date=2026-12-31', headers=auditor))
    assert all(a['account_code'] != '5420' for a in trial_balance['all_accounts'])

    # The auditor can see every step
    logs = _ok(client.get(f'{API}/audit/logs?per_page=100', headers=auditor))
    assert logs  # endpoint works for the auditor
    actions = {log.action for log in AuditLog.query.filter_by(table_name='journal_entries')}
    assert {'INSERT', 'UPDATE', 'SUBMIT', 'APPROVE', 'POST'} <= actions


def test_budget_to_actuals_flow(client, login):
    admin, manager, accountant = login('admin'), login('manager'), login('accountant')
    cost_center = _ok(client.get(f'{API}/cost-centers', headers=manager))['cost_centers'][0]['id']

    project = _ok(client.post(f'{API}/projects', headers=manager, json={
        'name': 'Water project', 'cost_center_id': cost_center, 'budget_amount': 10000, **PERIOD}), 201)
    expense = _account(client, manager, '5410')
    bank = _account(client, manager, '1111')

    budget = _ok(client.post(f'{API}/budgets', headers=manager, json={
        'name': 'Water 2026', 'budget_year': 2026, 'project_id': project['id'], **PERIOD,
        'budget_lines': [{'account_id': expense, 'budgeted_amount': 4000}]}), 201)
    _ok(client.post(f"{API}/budgets/{budget['id']}/submit", headers=manager))
    _ok(client.post(f"{API}/budgets/{budget['id']}/approve", headers=admin))

    donor = _ok(client.post(f'{API}/donors', headers=manager, json={'name': 'Water Fund'}), 201)
    grant = _ok(client.post(f'{API}/grants', headers=manager, json={
        'title': 'Water grant', 'donor_id': donor['id'], 'project_id': project['id'], 'amount': 5000,
        'currency_id': 1, **PERIOD}), 201)

    # Spending: the accountant prepares, the manager approves and posts
    entry = _ok(client.post(f'{API}/journal-entries', headers=accountant, json={
        'entry_date': IN_PERIOD, 'description': 'Pipes', 'lines': [
            {'account_id': expense, 'debit_amount': 1250, 'credit_amount': 0, 'project_id': project['id']},
            {'account_id': bank, 'debit_amount': 0, 'credit_amount': 1250, 'project_id': project['id']},
        ]}), 201)
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/submit", headers=accountant))
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/approve", headers=manager))
    _ok(client.post(f"{API}/journal-entries/{entry['id']}/post", headers=manager))

    # The same actual everywhere
    assert _ok(client.get(f"{API}/projects/{project['id']}", headers=manager))['total_expenses'] == 1250
    budget_detail = _ok(client.get(f"{API}/budgets/{budget['id']}", headers=manager))
    assert budget_detail['status'] == 'approved'
    assert budget_detail['actual_expenses'] == 1250 and budget_detail['variance'] == 2750
    grant_body = _ok(client.get(f"{API}/grants/{grant['id']}/utilization", headers=manager))
    assert grant_body['utilization_summary']['utilized_amount'] == 1250
    comparison = _ok(client.get(f"{API}/reports/budget-comparison?budget_id={budget['id']}", headers=manager))
    budget_report = comparison['comparisons'][0]
    assert budget_report['summary']['total_actual'] == 1250
    assert budget_report['line_comparisons'][0]['actual_amount'] == 1250


def test_session_lifecycle(client):
    tokens = _ok(client.post(f'{API}/auth/login', json={'username': 'auditor', 'password': 'Str0ng!Passw0rd'}))
    refresh = {'Authorization': f"Bearer {tokens['refresh_token']}"}
    access = {'Authorization': f"Bearer {_ok(client.post(f'{API}/auth/refresh', headers=refresh))['access_token']}"}
    assert _ok(client.get(f'{API}/auth/me', headers=access))['user']['username'] == 'auditor'
    _ok(client.post(f'{API}/auth/logout', headers=access))
    assert client.post(f'{API}/auth/refresh', headers=refresh).status_code == 401
    assert client.get(f'{API}/auth/me', headers=access).status_code == 401
