# backend/tests/test_crud_endpoints.py
"""G20 backend side: the detail/update/delete endpoints the frontend calls, and
the budget workflow (draft -> submitted -> approved)."""
from datetime import date
from decimal import Decimal

import pytest

from models import db, AuditLog, Budget, CostCenter, FixedAsset, Project, Supplier
from tests.conftest import account_id, balanced_lines

API = '/api/v1'


def _json(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


# ---------------------------------------------------------------- detail endpoints

def test_detail_endpoints_return_list_shape(client, login):
    headers = login('admin')
    db.session.add(Supplier(supplier_number='SUP000001', name='Supplier A'))
    db.session.add(FixedAsset(asset_number='FA000001', name='Laptop', purchase_date=date(2026, 1, 1),
                              purchase_cost=Decimal('1200'), useful_life_years=3))
    db.session.commit()

    cases = [
        ('/accounts', 'accounts'),
        ('/cost-centers', 'cost_centers'),
        ('/suppliers', 'suppliers'),
        ('/assets', 'assets'),
        ('/projects', 'projects'),
    ]
    for path, key in cases:
        item = _json(client.get(API + path, headers=headers))[key][0]
        detail = _json(client.get(f"{API}{path}/{item['id']}", headers=headers))
        missing = set(item) - set(detail)
        assert not missing, (path, missing)
        assert client.get(f'{API}{path}/999999', headers=headers).status_code == 404


def test_detail_endpoints_require_permission(client, login):
    headers = login('clerk')  # no supplier_read / asset_read
    assert client.get(f'{API}/suppliers/1', headers=headers).status_code == 403
    assert client.get(f'{API}/assets/1', headers=headers).status_code == 403


# ---------------------------------------------------------------- projects

def test_update_project(client, login):
    headers = login('manager')
    project = Project.query.first()
    body = _json(client.put(f'{API}/projects/{project.id}', headers=headers, json={
        'name': 'Renamed', 'budget_amount': 5000, 'start_date': '2026-01-01', 'end_date': '2026-12-31'}))
    assert body['name'] == 'Renamed' and body['budget_amount'] == 5000
    assert AuditLog.query.filter_by(table_name='projects', action='UPDATE').count() == 1


@pytest.mark.parametrize('payload', [
    {'name': ''},
    {'budget_amount': -1},
    {'start_date': '2026-12-31', 'end_date': '2026-01-01'},
    {'cost_center_id': 9999},
    {'start_date': 'not-a-date'},
])
def test_update_project_validation(client, login, payload):
    project = Project.query.first()
    assert client.put(f'{API}/projects/{project.id}', headers=login('manager'), json=payload).status_code == 400


def test_project_permissions(client, login):
    project = Project.query.first()
    assert client.put(f'{API}/projects/{project.id}', headers=login('accountant'),
                      json={'name': 'x'}).status_code == 403
    assert client.delete(f'{API}/projects/{project.id}', headers=login('auditor')).status_code == 403


def test_delete_project_in_use_is_refused(client, login, create_entry):
    project = Project.query.first()
    create_entry(balanced_lines(10, project_id=project.id))
    response = client.delete(f'{API}/projects/{project.id}', headers=login('manager'))
    assert response.status_code == 409
    assert response.get_json()['references']['journal_entry_lines'] == 2
    assert db.session.get(Project, project.id) is not None


def test_delete_unused_project(client, login):
    project = Project(code='CC1-P999', name='Unused', cost_center_id=CostCenter.query.first().id)
    db.session.add(project)
    db.session.commit()
    _json(client.delete(f'{API}/projects/{project.id}', headers=login('manager')))
    assert db.session.get(Project, project.id) is None


# ---------------------------------------------------------------- budgets

def _budget_payload(**extra):
    payload = {'name': 'Budget 2026', 'budget_year': 2026, 'start_date': '2026-01-01',
               'end_date': '2026-12-31', 'project_id': Project.query.first().id,
               'budget_lines': [{'account_id': account_id('5410'), 'budgeted_amount': '1500.50'}]}
    payload.update(extra)
    return payload


@pytest.fixture
def draft_budget(client, login):
    return _json(client.post(f'{API}/budgets', headers=login('manager'), json=_budget_payload()), 201)


def test_create_budget_totals_lines(draft_budget, client, login):
    assert draft_budget['status'] == 'draft' and draft_budget['total_budget'] == 1500.5
    detail = _json(client.get(f"{API}/budgets/{draft_budget['id']}", headers=login('auditor')))
    assert detail['budget_lines'][0]['budgeted_amount'] == 1500.5
    assert detail['created_by'] == 'Manager Test'


@pytest.mark.parametrize('override', [
    {'budget_lines': [{'account_id': 9999, 'budgeted_amount': 1}]},
    {'budget_lines': [{'account_id': None, 'budgeted_amount': 1}]},
    {'budget_lines': [{'account_id': 'ACCOUNT', 'budgeted_amount': -5}]},
    {'end_date': '2025-01-01'},
    {'start_date': 'bad'},
    {'name': ''},
])
def test_invalid_budget_leaves_nothing_behind(client, login, override):
    payload = _budget_payload(**override)
    if override.get('budget_lines') and override['budget_lines'][0]['account_id'] == 'ACCOUNT':
        payload['budget_lines'][0]['account_id'] = account_id('5410')
    assert client.post(f'{API}/budgets', headers=login('manager'), json=payload).status_code == 400
    assert Budget.query.count() == 0


def test_update_draft_replaces_lines(draft_budget, client, login):
    body = _json(client.put(f"{API}/budgets/{draft_budget['id']}", headers=login('manager'), json={
        'name': 'Revised', 'budget_lines': [
            {'account_id': account_id('5410'), 'budgeted_amount': 100},
            {'account_id': account_id('5410'), 'budgeted_amount': 200, 'period_month': 3},
        ]}))
    assert body['name'] == 'Revised' and body['total_budget'] == 300 and body['budget_lines_count'] == 2


def test_budget_workflow_with_segregation_of_duties(draft_budget, client, login):
    budget_id = draft_budget['id']
    manager, admin = login('manager'), login('admin')

    assert _json(client.post(f'{API}/budgets/{budget_id}/submit', headers=manager))['status'] == 'submitted'
    # submitted budgets are locked
    assert client.put(f'{API}/budgets/{budget_id}', headers=manager, json={'name': 'x'}).status_code == 409
    assert client.delete(f'{API}/budgets/{budget_id}', headers=manager).status_code == 409
    # the submitter cannot approve their own budget
    assert client.post(f'{API}/budgets/{budget_id}/approve', headers=manager).status_code == 403
    # another approver can
    body = _json(client.post(f'{API}/budgets/{budget_id}/approve', headers=admin, json={'notes': 'ok'}))
    assert body['status'] == 'approved' and body['approved_by'] == 'Admin Test' and body['approved_at']
    assert client.post(f'{API}/budgets/{budget_id}/approve', headers=admin).status_code == 409
    actions = [log.action for log in AuditLog.query.filter_by(table_name='budgets').order_by(AuditLog.id)]
    assert actions == ['INSERT', 'SUBMIT', 'APPROVE']


def test_reject_needs_reason_and_returns_to_draft(draft_budget, client, login):
    budget_id = draft_budget['id']
    _json(client.post(f'{API}/budgets/{budget_id}/submit', headers=login('manager')))
    admin = login('admin')
    assert client.post(f'{API}/budgets/{budget_id}/reject', headers=admin, json={}).status_code == 400
    body = _json(client.post(f'{API}/budgets/{budget_id}/reject', headers=admin,
                             json={'reason': 'split by quarter'}))
    assert body['status'] == 'draft' and body['review_notes'] == 'split by quarter'
    _json(client.put(f'{API}/budgets/{budget_id}', headers=login('manager'), json={'name': 'Again'}))


def test_approval_needs_budget_approve_permission(draft_budget, client, login):
    _json(client.post(f"{API}/budgets/{draft_budget['id']}/submit", headers=login('manager')))
    assert client.post(f"{API}/budgets/{draft_budget['id']}/approve",
                       headers=login('accountant')).status_code == 403


def test_budget_status_filter(draft_budget, client, login):
    headers = login('auditor')
    assert len(_json(client.get(f'{API}/budgets?status=draft', headers=headers))['budgets']) == 1
    assert _json(client.get(f'{API}/budgets?status=approved', headers=headers))['budgets'] == []
    assert client.get(f'{API}/budgets?status=bogus', headers=headers).status_code == 400


def test_empty_budget_cannot_be_submitted(client, login):
    body = _json(client.post(f'{API}/budgets', headers=login('manager'),
                             json=_budget_payload(budget_lines=[])), 201)
    assert client.post(f"{API}/budgets/{body['id']}/submit", headers=login('manager')).status_code == 400


def test_health_under_api_prefix(client):
    assert client.get(f'{API}/health').status_code in (200, 503)
