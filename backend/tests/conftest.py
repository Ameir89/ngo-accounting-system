# backend/tests/conftest.py
"""Shared fixtures: an in-memory SQLite app with minimal reference data.

Run from backend/:  python -m pytest
"""
import os

# app.py builds a module-level app at import time and needs a database URL.
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')

from datetime import date

import pytest
from flask import g
from werkzeug.security import generate_password_hash

from app import create_app
from models import (db, Role, User, Currency, Account, AccountType, CostCenter, Project,
                    OrganizationSettings)
from utils.permissions import DEFAULT_ROLES, role_permissions_json

PASSWORD = 'Str0ng!Passw0rd'

# username -> default role name
TEST_USERS = {
    'admin': 'Administrator',
    'manager': 'Financial Manager',
    'accountant': 'Accountant',
    'clerk': 'Data Entry Clerk',
    'auditor': 'Auditor',
}


def make_app(**config_overrides):
    app = create_app('testing', config_overrides or None)

    # The test keeps one app context open for direct DB access; Flask then
    # reuses it for every test request, so clear per-request state the way a
    # fresh production request context would.
    @app.before_request
    def _fresh_request_state():
        g.pop('current_user', None)

    return app


def seed_reference_data():
    """Roles, one user per default role, a few accounts, a cost center, a project
    and organization settings. Call inside an app context after create_all()."""
    db.session.add_all([
        Currency(code='USD', name='US Dollar', symbol='$', is_base_currency=True),
        Currency(code='EUR', name='Euro', symbol='E'),
    ])
    roles = {}
    for definition in DEFAULT_ROLES:
        roles[definition['name']] = Role(name=definition['name'], description=definition['description'],
                                         permissions=role_permissions_json(definition))
        db.session.add(roles[definition['name']])
    db.session.flush()
    for username, role_name in TEST_USERS.items():
        db.session.add(User(username=username, email=f'{username}@test.org',
                            password=generate_password_hash(PASSWORD),
                            first_name=username.title(), last_name='Test',
                            role_id=roles[role_name].id))
    db.session.add_all([
        Account(code='1111', name='Bank', account_type=AccountType.ASSET),
        Account(code='4100', name='Grant Revenue', account_type=AccountType.REVENUE),
        Account(code='5410', name='Office Supplies', account_type=AccountType.EXPENSE),
    ])
    cost_center = CostCenter(code='CC1', name='Main')
    db.session.add(cost_center)
    db.session.flush()
    db.session.add(Project(code='CC1-P001', name='Project One', cost_center_id=cost_center.id))
    db.session.add(OrganizationSettings(organization_name='Test NGO', base_currency_id=1,
                                        fiscal_year_start=date(2026, 1, 1),
                                        fiscal_year_end=date(2026, 12, 31)))
    db.session.commit()


@pytest.fixture
def app():
    app = make_app()
    with app.app_context():
        db.create_all()
        seed_reference_data()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(client):
    """login(username='admin', ip=...) -> Authorization headers."""
    def _login(username='admin', ip='10.0.0.1'):
        response = client.post('/api/v1/auth/login', json={'username': username, 'password': PASSWORD},
                               environ_base={'REMOTE_ADDR': ip})
        assert response.status_code == 200, response.get_json()
        return {'Authorization': f"Bearer {response.get_json()['access_token']}"}
    return _login


def account_id(code):
    return Account.query.filter_by(code=code).first().id


def balanced_lines(amount=100, debit_code='5410', credit_code='1111', **line_extra):
    return [
        {'account_id': account_id(debit_code), 'debit_amount': amount, 'credit_amount': 0, **line_extra},
        {'account_id': account_id(credit_code), 'debit_amount': 0, 'credit_amount': amount, **line_extra},
    ]


def entry_payload(lines, entry_date=None, **extra):
    payload = {'entry_date': (entry_date or date.today()).isoformat(), 'description': 'test entry',
               'lines': lines}
    payload.update(extra)
    return payload


@pytest.fixture
def create_entry(client, login):
    """create_entry(lines=None, entry_date=None, post=False, headers=None) -> response JSON."""
    def _create(lines=None, entry_date=None, post=False, headers=None, **extra):
        headers = headers or login('admin')
        response = client.post('/api/v1/journal-entries', headers=headers,
                               json=entry_payload(lines or balanced_lines(), entry_date, **extra))
        assert response.status_code == 201, response.get_json()
        body = response.get_json()
        if post:
            posted = client.post(f"/api/v1/journal-entries/{body['id']}/post", headers=headers)
            assert posted.status_code == 200, posted.get_json()
        return body
    return _create
