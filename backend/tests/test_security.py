# backend/tests/test_security.py
import secrets

import pytest

from app import create_app
from models import AuditLog, User
from tests.conftest import PASSWORD

LOGIN_URL = '/api/v1/auth/login'
PROTECTED_URL = '/api/v1/journal-entries'


# ---------------------------------------------------------------- tokens

def test_token_never_printed(client, login, capsys):
    headers = login()
    client.get(PROTECTED_URL, headers=headers)
    client.get('/api/v1/users', headers=login('clerk'))  # denied request path too
    out = capsys.readouterr()
    token = headers['Authorization'].split()[1]
    assert token not in out.out and token not in out.err
    assert 'Authorization header' not in out.out


def test_invalid_token_response_has_no_details(client):
    response = client.get(PROTECTED_URL, headers={'Authorization': 'Bearer not.a.token'})
    assert response.status_code == 401 and set(response.get_json()) == {'message'}


def test_logout_revokes_access_token(client, login):
    headers = login()
    assert client.post('/api/v1/auth/logout', headers=headers).status_code == 200
    response = client.get(PROTECTED_URL, headers=headers)
    assert response.status_code == 401 and 'revoked' in response.get_json()['message']


def test_logout_all_revokes_every_session(client, login):
    first, second = login(), login()
    assert client.post('/api/v1/auth/logout-all', headers=first).status_code == 200
    assert client.get(PROTECTED_URL, headers=first).status_code == 401
    assert client.get(PROTECTED_URL, headers=second).status_code == 401


def test_password_change_revokes_tokens(client, login):
    headers = login()
    response = client.put('/api/v1/auth/change-password', headers=headers,
                          json={'current_password': PASSWORD, 'new_password': 'N3w!Password'})
    assert response.status_code == 200, response.get_json()
    assert client.get(PROTECTED_URL, headers=headers).status_code == 401


def test_deactivated_user_is_rejected(client, login, app):
    headers = login('clerk')
    user = User.query.filter_by(username='clerk').one()
    user.is_active = False
    from models import db
    db.session.commit()
    assert client.get(PROTECTED_URL, headers=headers).status_code == 401


# ---------------------------------------------------------------- login protection

def test_login_rate_limited(client):
    codes = [client.post(LOGIN_URL, json={'username': 'nobody', 'password': 'Wrong!pass1'},
                         environ_base={'REMOTE_ADDR': '10.9.9.9'}).status_code for _ in range(12)]
    assert 429 in codes


def test_x_forwarded_for_cannot_bypass_lockout(client):
    for i in range(5):
        client.post(LOGIN_URL, json={'username': 'admin', 'password': 'Wrong!pass1'},
                    headers={'X-Forwarded-For': f'1.2.3.{i}'}, environ_base={'REMOTE_ADDR': '10.7.7.7'})
    response = client.post(LOGIN_URL, json={'username': 'admin', 'password': PASSWORD},
                           headers={'X-Forwarded-For': '8.8.8.8'}, environ_base={'REMOTE_ADDR': '10.7.7.7'})
    assert response.status_code == 429  # locked by the real address; spoofed header ignored


def test_login_events_are_audited(client, login):
    login('manager')
    client.post(LOGIN_URL, json={'username': 'manager', 'password': 'Wrong!pass1'},
                environ_base={'REMOTE_ADDR': '10.1.1.1'})
    client.post(LOGIN_URL, json={'username': 'ghost', 'password': 'Wrong!pass1'},
                environ_base={'REMOTE_ADDR': '10.1.1.2'})  # unknown user: security log, no crash
    manager = User.query.filter_by(username='manager').one()
    actions = {log.action for log in AuditLog.query.filter_by(user_id=manager.id)}
    assert {'LOGIN_SUCCESS', 'LOGIN_FAILED'} <= actions


# ---------------------------------------------------------------- headers / config

def test_security_headers_present(client):
    response = client.get('/api/docs')
    assert response.headers.get('X-Frame-Options') == 'DENY'
    assert "default-src 'none'" in response.headers.get('Content-Security-Policy', '')
    assert response.headers.get('X-Content-Type-Options') == 'nosniff'
    assert 'Strict-Transport-Security' not in response.headers  # FORCE_HTTPS is off by default


def test_production_refuses_weak_or_missing_secrets(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', 'your-secret-key-here-change-in-production-abcdef')
    monkeypatch.setattr(ProductionConfig, 'JWT_SECRET_KEY', None)
    with pytest.raises(RuntimeError, match='SECRET_KEY, JWT_SECRET_KEY'):
        create_app('production')


def test_production_starts_with_strong_secrets(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', secrets.token_urlsafe(64))
    monkeypatch.setattr(ProductionConfig, 'JWT_SECRET_KEY', secrets.token_urlsafe(64))
    assert create_app('production').config['DEBUG'] is False


def test_production_refuses_a_malformed_two_factor_key(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', secrets.token_urlsafe(64))
    monkeypatch.setattr(ProductionConfig, 'JWT_SECRET_KEY', secrets.token_urlsafe(64))
    monkeypatch.setattr(ProductionConfig, 'TWO_FACTOR_ENCRYPTION_KEY', 'CHANGE_ME')
    with pytest.raises(RuntimeError, match='TWO_FACTOR_ENCRYPTION_KEY'):
        create_app('production')
    from cryptography.fernet import Fernet
    monkeypatch.setattr(ProductionConfig, 'TWO_FACTOR_ENCRYPTION_KEY', Fernet.generate_key().decode())
    assert create_app('production').config['DEBUG'] is False


def test_production_cors_only_allows_configured_origins(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', secrets.token_urlsafe(64))
    monkeypatch.setattr(ProductionConfig, 'JWT_SECRET_KEY', secrets.token_urlsafe(64))
    monkeypatch.setenv('CORS_ORIGINS', 'https://app.example.org')
    client = create_app('production').test_client()
    allowed = client.get('/api/docs', headers={'Origin': 'https://app.example.org'})
    denied = client.get('/api/docs', headers={'Origin': 'https://evil.example.com'})
    assert allowed.headers.get('Access-Control-Allow-Origin') == 'https://app.example.org'
    assert 'Access-Control-Allow-Origin' not in denied.headers


def test_generated_admin_password_is_strong():
    from database_setup import _generate_admin_password
    from utils.validators import validate_password
    passwords = {_generate_admin_password() for _ in range(20)}
    assert len(passwords) == 20
    assert all(len(p) == 20 and validate_password(p) for p in passwords)
