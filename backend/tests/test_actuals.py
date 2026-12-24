# backend/tests/test_actuals.py
"""G15: one definition of actual expenditure, the same number everywhere.

Scenario on project CC1-P001, period 2026-03-01 .. 2026-06-30:

    posted  expense 100 (in period)                     +100
    posted  equipment purchase 500 (asset, not expense)    0
    draft   expense 50                                     0
    posted  refund of 30 (credit to the expense account)  -30
    posted  expense 40, then reversed                      0
    posted  EUR expense 10 at rate 1.1                    +11
    posted  expense 200 dated before the period        (project total only)

    actual in period = 81.00; project total (no dates) = 281.00
"""
from datetime import date
from decimal import Decimal

import pytest

from models import (db, Account, AccountType, Budget, BudgetLine, Currency, Donor, Grant,
                    GrantStatus, Project)
from services.actuals_service import actual_expenses
from tests.conftest import account_id, balanced_lines

PERIOD_START, PERIOD_END = date(2026, 3, 1), date(2026, 6, 30)
IN_PERIOD, BEFORE_PERIOD = date(2026, 4, 15), date(2026, 1, 10)


@pytest.fixture
def scenario(app, client, login, create_entry):
    db.session.add(Account(code='1500', name='Equipment', account_type=AccountType.ASSET))
    db.session.commit()
    project = Project.query.filter_by(code='CC1-P001').one()
    tag = {'project_id': project.id}
    headers = login('admin')

    create_entry(balanced_lines(100, '5410', '1111', **tag), IN_PERIOD, post=True, headers=headers)
    create_entry(balanced_lines(500, '1500', '1111', **tag), IN_PERIOD, post=True, headers=headers)
    create_entry(balanced_lines(50, '5410', '1111', **tag), IN_PERIOD, post=False, headers=headers)
    create_entry(balanced_lines(30, '1111', '5410', **tag), IN_PERIOD, post=True, headers=headers)
    reversed_entry = create_entry(balanced_lines(40, '5410', '1111', **tag), IN_PERIOD, post=True,
                                  headers=headers)
    response = client.post(f"/api/v1/journal-entries/{reversed_entry['id']}/reverse", headers=headers,
                           json={'reason': 'duplicate', 'reversal_date': IN_PERIOD.isoformat()})
    assert response.status_code == 201, response.get_json()
    eur = Currency.query.filter_by(code='EUR').one()
    create_entry(balanced_lines(10, '5410', '1111', **tag), IN_PERIOD, post=True, headers=headers,
                 currency_id=eur.id, exchange_rate=1.1)
    create_entry(balanced_lines(200, '5410', '1111', **tag), BEFORE_PERIOD, post=True, headers=headers)

    donor = Donor(name='Donor A', email='donor@test.org')
    db.session.add(donor)
    db.session.flush()
    grant = Grant(grant_number='GR2026-0001', title='Grant A', donor_id=donor.id, project_id=project.id,
                  amount=Decimal('1000'), currency_id=1, start_date=PERIOD_START, end_date=PERIOD_END,
                  status=GrantStatus.ACTIVE)
    budget = Budget(name='Budget A', budget_year=2026, project_id=project.id, total_budget=Decimal('1000'),
                    start_date=PERIOD_START, end_date=PERIOD_END)
    db.session.add_all([grant, budget])
    db.session.flush()
    db.session.add(BudgetLine(budget_id=budget.id, account_id=account_id('5410'), budgeted_amount=Decimal('600')))
    db.session.commit()
    return {'project': project, 'grant': grant, 'budget': budget, 'headers': headers}


def _get(client, url, headers):
    response = client.get(url, headers=headers)
    assert response.status_code == 200, (url, response.get_json())
    return response.get_json()


def test_service_definition(scenario):
    project = scenario['project']
    assert actual_expenses(project_id=project.id, start_date=PERIOD_START, end_date=PERIOD_END) == Decimal('81.00')
    assert actual_expenses(project_id=project.id) == Decimal('281.00')


def test_every_endpoint_reports_the_same_actual(client, scenario):
    headers, project, grant, budget = (scenario[k] for k in ('headers', 'project', 'grant', 'budget'))
    period = f"start_date={PERIOD_START.isoformat()}&end_date={PERIOD_END.isoformat()}"

    in_period = {
        'project expenses (period)': _get(client, f'/api/v1/projects/{project.id}/expenses?{period}',
                                          headers)['total_expenses'],
        'project summary report (period)': _get(
            client, f'/api/v1/reports/project-financial-summary?project_id={project.id}&{period}',
            headers)['projects'][0]['financial']['total_expenses'],
        'budget list': _get(client, '/api/v1/budgets', headers)['budgets'][0]['actual_expenses'],
        'budget lines': _get(client, f'/api/v1/budgets/{budget.id}/lines',
                             headers)['budget_lines'][0]['actual_expenses'],
        'grant list': _get(client, '/api/v1/grants', headers)['grants'][0]['financial']['utilized_amount'],
        'grant summary': _get(client, '/api/v1/grants/summary', headers),
        'grant utilization': _get(client, f'/api/v1/grants/{grant.id}/utilization',
                                  headers)['utilization_summary']['utilized_amount'],
        'grant utilization report': _get(client, '/api/v1/reports/grant-utilization',
                                         headers),
    }
    in_period['grant summary'] = _find_number(in_period['grant summary'], 'total_utilized')
    in_period['grant utilization report'] = _find_number(in_period['grant utilization report'],
                                                         'utilized_amount')
    assert {name: float(value) for name, value in in_period.items()} == \
        {name: 81.0 for name in in_period}, in_period

    project_total = _get(client, '/api/v1/projects', headers)['projects'][0]['total_expenses']
    assert project_total == 281.0


def test_expense_breakdown_excludes_non_expense_accounts(client, scenario):
    body = _get(client, f"/api/v1/projects/{scenario['project'].id}/expenses", scenario['headers'])
    assert [row['account_code'] for row in body['expenses_by_account']] == ['5410']
    assert body['expenses_by_account'][0]['amount'] == 281.0


def test_grant_without_project_has_zero_actual(client, scenario):
    grant = scenario['grant']
    grant.project_id = None
    db.session.commit()
    body = _get(client, f'/api/v1/grants/{grant.id}/utilization', scenario['headers'])
    assert body['utilization_summary']['utilized_amount'] == 0
    assert body['monthly_utilization'] == []


def _find_number(payload, key):
    """First value of `key` anywhere in a nested JSON payload."""
    if isinstance(payload, dict):
        if key in payload and isinstance(payload[key], (int, float)):
            return payload[key]
        values = payload.values()
    elif isinstance(payload, list):
        values = payload
    else:
        return None
    for value in values:
        found = _find_number(value, key)
        if found is not None:
            return found
    return None
