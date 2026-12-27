# backend/tests/test_reports_package.py
"""api/reports was split into a package (Phase 8): the URLs, endpoint names
and guards must stay exactly those of the former single module."""
import pytest

REPORT_ROUTES = {
    '/api/v1/reports/aging-analysis': 'reports.aging_analysis',
    '/api/v1/reports/balance-sheet': 'reports.balance_sheet',
    '/api/v1/reports/budget-comparison': 'reports.budget_comparison_report',
    '/api/v1/reports/cash-flow': 'reports.cash_flow_statement',
    '/api/v1/reports/grant-utilization': 'reports.grant_utilization_report',
    '/api/v1/reports/income-statement': 'reports.income_statement',
    '/api/v1/reports/project-financial-summary': 'reports.project_financial_summary',
    '/api/v1/reports/trial-balance': 'reports.trial_balance',
}


def test_the_report_routes_are_unchanged(app):
    routes = {rule.rule: rule.endpoint for rule in app.url_map.iter_rules() if rule.endpoint.startswith('reports.')}
    assert routes == REPORT_ROUTES


def test_builders_are_still_importable_from_api_reports():
    from api.reports import build_balance_sheet, build_income_statement, build_trial_balance, reports_bp
    assert reports_bp.name == 'reports'
    assert all(callable(f) for f in (build_balance_sheet, build_income_statement, build_trial_balance))


@pytest.mark.parametrize('url', sorted(REPORT_ROUTES))
def test_every_report_still_needs_a_signed_in_user(client, url):
    assert client.get(url).status_code == 401


@pytest.mark.parametrize('url', sorted(REPORT_ROUTES))
def test_every_report_answers_a_reader(client, login, url):
    headers = login('auditor')
    params = {'as_of_date': '2026-12-31', 'start_date': '2026-01-01', 'end_date': '2026-12-31',
              'period_start': '2026-01-01', 'period_end': '2026-12-31', 'report_type': 'payables'}
    response = client.get(url, headers=headers, query_string=params)
    assert response.status_code == 200, (url, response.status_code, response.get_json())
