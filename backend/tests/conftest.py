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
def app(tmp_path):
    app = make_app(UPLOAD_FOLDER=str(tmp_path / 'uploads'))
    with app.app_context():
        db.create_all()
        seed_reference_data()
        yield app
        db.session.remove()
        db.drop_all()
        db.engine.dispose()  # close the pooled SQLite connections (ResourceWarning otherwise)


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
def review_and_post(client, login):
    """review_and_post(entry, creator_headers): submit, approve and post an entry
    the way the maker-checker workflow requires (G12). The reviewer is the
    manager, or the admin when the manager prepared the entry."""
    reviewers = {}

    def _reviewer(entry):
        manager = User.query.filter_by(username='manager').first()
        name = 'admin' if entry['created_by'] == manager.id else 'manager'
        if name not in reviewers:
            reviewers[name] = login(name)
        return reviewers[name]

    def _run(entry, creator_headers):
        url = f"/api/v1/journal-entries/{entry['id']}"
        submitted = client.post(f"{url}/submit", headers=creator_headers)
        assert submitted.status_code == 200, submitted.get_json()
        reviewer = _reviewer(entry)
        approved = client.post(f"{url}/approve", headers=reviewer)
        assert approved.status_code == 200, approved.get_json()
        posted = client.post(f"{url}/post", headers=reviewer)
        assert posted.status_code == 200, posted.get_json()
        return posted.get_json()['entry']
    return _run


@pytest.fixture
def reverse_entry(client, login):
    """reverse_entry(entry_id, headers, **body) -> the posted reversal.

    With segregation of duties on, the reversal is created submitted (Phase 7)
    and another user approves and posts it: the manager, or the admin when the
    manager asked for the reversal."""
    def _run(entry_id, headers, **body):
        url = '/api/v1/journal-entries'
        response = client.post(f"{url}/{entry_id}/reverse", headers=headers, json=body)
        assert response.status_code == 201, response.get_json()
        reversal = response.get_json()
        if not reversal.get('pending_review'):
            return reversal
        manager = User.query.filter_by(username='manager').first()
        reviewer = login('admin' if reversal['created_by'] == manager.id else 'manager')
        approved = client.post(f"{url}/{reversal['id']}/approve", headers=reviewer)
        assert approved.status_code == 200, approved.get_json()
        posted = client.post(f"{url}/{reversal['id']}/post", headers=reviewer)
        assert posted.status_code == 200, posted.get_json()
        return posted.get_json()['entry']
    return _run


@pytest.fixture
def create_entry(client, login, review_and_post):
    """create_entry(lines=None, entry_date=None, post=False, headers=None) -> response JSON."""
    def _create(lines=None, entry_date=None, post=False, headers=None, **extra):
        headers = headers or login('admin')
        response = client.post('/api/v1/journal-entries', headers=headers,
                               json=entry_payload(lines or balanced_lines(), entry_date, **extra))
        assert response.status_code == 201, response.get_json()
        body = response.get_json()
        if post:
            review_and_post(body, headers)
        return body
    return _create
