# backend/tests/test_permissions.py
import json
import re
from pathlib import Path

import pytest

from models import Role
from utils.permissions import ALL_PERMISSIONS, DEFAULT_ROLES

API_DIR = Path(__file__).resolve().parent.parent / 'api'


def checked_permissions():
    found = set()
    for path in API_DIR.glob('*.py'):
        found |= set(re.findall(r"check_permission\('([a-z_]+)'\)", path.read_text(encoding='utf-8')))
    return found


def role(name):
    return next(r for r in DEFAULT_ROLES if r['name'] == name)


def test_every_checked_permission_is_declared():
    assert checked_permissions() - set(ALL_PERMISSIONS) == set()


def test_default_roles_only_use_declared_permissions():
    for definition in DEFAULT_ROLES:
        unknown = set(definition['permissions']) - set(ALL_PERMISSIONS) - {'*'}
        assert not unknown, (definition['name'], unknown)


def test_role_matrix_rules():
    assert role('Administrator')['permissions'] == ['*']
    auditor = set(role('Auditor')['permissions'])
    assert 'audit_read' in auditor and all(p.endswith('_read') for p in auditor)
    assert 'journal_post' not in role('Accountant')['permissions']
    assert 'journal_post' not in role('Data Entry Clerk')['permissions']
    manager = set(role('Financial Manager')['permissions'])
    assert {'journal_post', 'grant_create', 'donor_read', 'currency_read', 'audit_read'} <= manager
    assert not manager & {'user_admin', 'user_create', 'system_admin'}


@pytest.mark.parametrize('path', ['/api/v1/users', '/api/v1/users/roles', '/api/v1/audit/logs',
                                  '/api/v1/organization/settings', '/api/v1/organization/fiscal-year'])
def test_registered_modules_reachable_for_admin(client, login, path):
    response = client.get(path, headers=login())
    assert response.status_code == 200, (path, response.status_code, response.get_data(as_text=True)[:300])


@pytest.mark.parametrize('path', ['/api/v1/users', '/api/v1/audit/logs', '/api/v1/organization/settings'])
def test_registered_modules_enforce_permissions(client, login, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers=login('clerk')).status_code == 403


def test_auditor_can_read_audit_log(client, login):
    assert client.get('/api/v1/audit/logs', headers=login('auditor')).status_code == 200


def test_sync_roles_updates_existing_database(app):
    from database_setup import sync_default_roles
    from models import db
    stale = Role.query.filter_by(name='Auditor').one()
    stale.permissions = '["account_read"]'
    db.session.commit()
    sync_default_roles()
    assert 'audit_read' in json.loads(Role.query.filter_by(name='Auditor').one().permissions)
