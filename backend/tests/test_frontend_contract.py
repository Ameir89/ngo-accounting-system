# backend/tests/test_frontend_contract.py
"""G20: the frontend only calls endpoints that exist.

* every request in frontend/src/services/api.js matches a backend route and method;
* every apiService.<group>.<method> used anywhere in frontend/src is defined.
"""
import re
from pathlib import Path

import pytest
from werkzeug.exceptions import MethodNotAllowed, NotFound

FRONTEND_SRC = Path(__file__).resolve().parents[2] / 'frontend' / 'src'
API_JS = FRONTEND_SRC / 'services' / 'api.js'
API_PREFIX = '/api/v1'

CALL = re.compile(r'\bapi\.(get|post|put|delete|patch)\(\s*([`"\'])(.+?)\2')
USAGE = re.compile(r'apiService\.([A-Za-z]+)\.([A-Za-z]+)')

pytestmark = pytest.mark.skipif(not API_JS.exists(), reason='frontend sources not present')


def _api_js():
    return API_JS.read_text(encoding='utf-8')


def _service_section():
    text = _api_js()
    start = text.index('export const apiService = {')
    return text[start:text.index('\n};', start)]


def _defined_methods():
    """{(group, method)} from the apiService object literal (2-space indented groups)."""
    defined, group = set(), None
    for line in _service_section().splitlines():
        group_match = re.match(r'^  ([A-Za-z]+): \{', line)
        if group_match:
            group = group_match.group(1)
            continue
        method_match = re.match(r'^    ([A-Za-z]+):', line)
        if group and method_match:
            defined.add((group, method_match.group(1)))
    return defined


def _frontend_calls():
    calls = []
    for method, _quote, path in CALL.findall(_service_section()):
        concrete = re.sub(r'\$\{[^}]+\}', '1', path)
        calls.append((method.upper(), path, API_PREFIX + concrete))
    return calls


def test_api_js_is_parsed():
    assert len(_frontend_calls()) > 50
    assert ('budgets', 'approve') in _defined_methods()


def test_every_frontend_request_has_a_backend_route(app):
    adapter = app.url_map.bind('localhost')
    broken = []
    for method, template, url in _frontend_calls():
        try:
            adapter.match(url, method=method)
        except (NotFound, MethodNotAllowed) as error:
            broken.append(f'{method} {template} -> {type(error).__name__}')
    assert not broken, 'Frontend calls without a backend route:\n' + '\n'.join(broken)


def test_every_used_service_method_is_defined():
    defined = _defined_methods()
    missing = set()
    for path in FRONTEND_SRC.rglob('*'):
        if path.suffix in ('.js', '.jsx') and path != API_JS:
            for group, method in USAGE.findall(path.read_text(encoding='utf-8')):
                if (group, method) not in defined:
                    missing.add(f'apiService.{group}.{method} ({path.relative_to(FRONTEND_SRC)})')
    # dashboard.getSummary is optional: the hook checks for it and falls back.
    missing = {m for m in missing if not m.startswith('apiService.dashboard.getSummary ')}
    assert not missing, 'Used but not defined in api.js:\n' + '\n'.join(sorted(missing))


def test_frontend_get_endpoints_do_not_crash(app, client, login, create_entry):
    """Every GET the frontend makes answers without a server error on a small
    data set (admin, so permissions are not the reason for a pass)."""
    from datetime import date
    from decimal import Decimal
    from models import (db, Budget, BudgetLine, Donor, FixedAsset, Grant, GrantStatus, Project,
                        Supplier)
    from tests.conftest import account_id, balanced_lines

    project = Project.query.first()
    create_entry(balanced_lines(100, project_id=project.id), post=True)
    donor = Donor(name='Donor', email='d@test.org')
    db.session.add_all([donor, Supplier(supplier_number='SUP000001', name='Supplier'),
                        FixedAsset(asset_number='FA000001', name='Laptop', purchase_date=date(2026, 1, 1),
                                   purchase_cost=Decimal('1200'), useful_life_years=3)])
    db.session.flush()
    db.session.add(Grant(grant_number='GR2026-0001', title='Grant', donor_id=donor.id, project_id=project.id,
                         amount=Decimal('1000'), currency_id=1, start_date=date(2026, 1, 1),
                         end_date=date(2026, 12, 31), status=GrantStatus.ACTIVE))
    budget = Budget(name='Budget', budget_year=2026, project_id=project.id, total_budget=Decimal('500'),
                    start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
    db.session.add(budget)
    db.session.flush()
    db.session.add(BudgetLine(budget_id=budget.id, account_id=account_id('5410'), budgeted_amount=Decimal('500')))
    db.session.commit()

    headers = login('admin')
    errors = []
    for method, template, url in _frontend_calls():
        if method != 'GET':
            continue
        response = client.get(url, headers=headers)
        if response.status_code >= 500:
            errors.append(f'{template} -> {response.status_code} {response.get_data(as_text=True)[:200]}')
    assert not errors, 'Server errors:\n' + '\n'.join(errors)
