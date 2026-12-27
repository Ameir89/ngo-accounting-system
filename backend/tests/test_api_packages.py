# backend/tests/test_api_packages.py
"""api/reports (Phase 8), api/users and api/suppliers (Phase 9) were split
into packages: the URLs, endpoint names, methods and guards must stay exactly
those of the former single modules."""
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


# (url, endpoint, methods) of api/users and api/suppliers before the split
USERS_AND_SUPPLIERS = {
    ('/api/v1/suppliers', 'suppliers.create_supplier', 'POST'),
    ('/api/v1/suppliers', 'suppliers.get_suppliers', 'GET'),
    ('/api/v1/suppliers/<int:supplier_id>', 'suppliers.delete_supplier', 'DELETE'),
    ('/api/v1/suppliers/<int:supplier_id>', 'suppliers.get_supplier', 'GET'),
    ('/api/v1/suppliers/<int:supplier_id>', 'suppliers.update_supplier', 'PUT'),
    ('/api/v1/suppliers/<int:supplier_id>/invoices', 'suppliers.get_supplier_invoices', 'GET'),
    ('/api/v1/suppliers/<int:supplier_id>/purchase-orders', 'suppliers.get_supplier_purchase_orders', 'GET'),
    ('/api/v1/suppliers/analytics/summary', 'suppliers.get_suppliers_analytics', 'GET'),
    ('/api/v1/suppliers/invoices', 'suppliers.create_supplier_invoice', 'POST'),
    ('/api/v1/suppliers/invoices/<int:invoice_id>', 'suppliers.get_supplier_invoice', 'GET'),
    ('/api/v1/suppliers/invoices/<int:invoice_id>/approve', 'suppliers.approve_supplier_invoice', 'POST'),
    ('/api/v1/suppliers/invoices/<int:invoice_id>/cancel', 'suppliers.cancel_supplier_invoice', 'POST'),
    ('/api/v1/suppliers/invoices/<int:invoice_id>/payments', 'suppliers.get_invoice_payments', 'GET'),
    ('/api/v1/suppliers/invoices/<int:invoice_id>/payments', 'suppliers.record_payment', 'POST'),
    ('/api/v1/suppliers/purchase-orders', 'suppliers.create_purchase_order', 'POST'),
    ('/api/v1/suppliers/purchase-orders/<int:po_id>', 'suppliers.get_purchase_order', 'GET'),
    ('/api/v1/suppliers/purchase-orders/<int:po_id>/status', 'suppliers.update_purchase_order_status', 'PUT'),
    ('/api/v1/suppliers/reconciliation/ap', 'suppliers.ap_reconciliation', 'GET'),
    ('/api/v1/users', 'users.create_user', 'POST'),
    ('/api/v1/users', 'users.get_users', 'GET'),
    ('/api/v1/users/<int:user_id>', 'users.get_user', 'GET'),
    ('/api/v1/users/<int:user_id>', 'users.update_user', 'PUT'),
    ('/api/v1/users/<int:user_id>/activity', 'users.get_user_activity', 'GET'),
    ('/api/v1/users/<int:user_id>/change-password', 'users.change_user_password', 'POST'),
    ('/api/v1/users/<int:user_id>/permissions', 'users.get_user_permissions', 'GET'),
    ('/api/v1/users/<int:user_id>/reset-password', 'users.reset_user_password', 'POST'),
    ('/api/v1/users/<int:user_id>/two-factor/reset', 'users.reset_user_two_factor', 'POST'),
    ('/api/v1/users/<int:user_id>/unlock', 'users.unlock_user', 'POST'),
    ('/api/v1/users/analytics', 'users.get_user_analytics', 'GET'),
    ('/api/v1/users/roles', 'users.create_role', 'POST'),
    ('/api/v1/users/roles', 'users.get_roles', 'GET'),
    ('/api/v1/users/roles/<int:role_id>', 'users.update_role', 'PUT'),
    ('/api/v1/users/roles/<int:role_id>/two-factor', 'users.set_role_two_factor', 'PUT'),
}


def test_the_users_and_suppliers_routes_are_unchanged(app):
    routes = {(rule.rule, rule.endpoint, ','.join(sorted(rule.methods - {'HEAD', 'OPTIONS'})))
              for rule in app.url_map.iter_rules() if rule.endpoint.startswith(('users.', 'suppliers.'))}
    assert routes == USERS_AND_SUPPLIERS


@pytest.mark.parametrize('url', sorted({url for url, _, methods in USERS_AND_SUPPLIERS if 'GET' in methods}))
def test_users_and_suppliers_reads_still_need_their_permission(client, login, url):
    url = url.replace('<int:supplier_id>', '1').replace('<int:user_id>', '1').replace('<int:invoice_id>', '1')         .replace('<int:po_id>', '1').replace('<int:role_id>', '1')
    assert client.get(url).status_code == 401
    # The clerk role has neither user_read nor the supplier analytics: refused, never 500
    assert client.get(url, headers=login('clerk')).status_code in (200, 403, 404)
