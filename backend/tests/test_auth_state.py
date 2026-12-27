# backend/tests/test_auth_state.py
"""G07: sessions, lockout and reset tokens are shared state, not per-process memory.

Two app instances on one database file stand in for two Gunicorn workers (or
for the same server before and after a restart).
"""
from datetime import datetime, timedelta

import pytest

import api.auth as auth_module
from models import db, UserSession, PasswordResetToken, IpLockout, LoginAttempt
from tests.conftest import PASSWORD, make_app, seed_reference_data

LOGIN = '/api/v1/auth/login'
REFRESH = '/api/v1/auth/refresh'
PROTECTED = '/api/v1/journal-entries'


@pytest.fixture
def workers(tmp_path):
    uri = f"sqlite:///{(tmp_path / 'shared.db').as_posix()}"
    first, second = make_app(SQLALCHEMY_DATABASE_URI=uri), make_app(SQLALCHEMY_DATABASE_URI=uri)
    with first.app_context():
        db.create_all()
        seed_reference_data()
    yield first, second
    for app in (first, second):
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def _login(client, username='admin', password=PASSWORD, ip='10.0.0.1'):
    return client.post(LOGIN, json={'username': username, 'password': password},
                       environ_base={'REMOTE_ADDR': ip})


def _bearer(token):
    return {'Authorization': f'Bearer {token}'}


# ---------------------------------------------------------------- across workers

def test_refresh_works_on_another_worker(workers):
    first, second = workers
    tokens = _login(first.test_client()).get_json()
    response = second.test_client().post(REFRESH, headers=_bearer(tokens['refresh_token']))
    assert response.status_code == 200, response.get_json()
    new_access = response.get_json()['access_token']
    assert second.test_client().get(PROTECTED, headers=_bearer(new_access)).status_code == 200


def test_logout_on_one_worker_ends_session_on_the_other(workers):
    first, second = workers
    tokens = _login(first.test_client()).get_json()
    assert first.test_client().post('/api/v1/auth/logout',
                                    headers=_bearer(tokens['access_token'])).status_code == 200
    assert second.test_client().post(REFRESH, headers=_bearer(tokens['refresh_token'])).status_code == 401


def test_lockout_is_shared_between_workers(workers):
    first, second = workers
    for _ in range(5):
        assert _login(first.test_client(), password='wrong').status_code == 401
    response = _login(second.test_client())  # correct password, other worker
    assert response.status_code == 429
    assert response.get_json()['locked_until']


def test_account_lockout_applies_from_every_ip_and_expires(workers):
    """Phase 7: guessing one account's password from many addresses is stopped."""
    first, _ = workers
    client = first.test_client()
    for n in range(5):
        _login(client, password='wrong', ip=f'10.9.9.{n}')
    locked = _login(client, ip='10.1.1.1')  # correct password, fresh address
    assert locked.status_code == 429 and locked.get_json()['code'] == 'account_locked'
    assert _login(client, username='manager', ip='10.9.9.1').status_code == 200  # other accounts unaffected
    with first.app_context():
        LoginAttempt.query.filter_by(username='admin').update(
            {'attempted_at': datetime.utcnow() - timedelta(minutes=16)})
        db.session.commit()
    assert _login(client, ip='10.1.1.1').status_code == 200


def test_unknown_usernames_lock_like_real_ones(workers):
    """The answer does not reveal which usernames exist."""
    first, _ = workers
    client = first.test_client()
    for _ in range(5):
        _login(client, username='nobody', password='wrong', ip='10.7.7.7')
    response = _login(client, username='nobody', password='wrong', ip='10.7.7.8')
    assert response.status_code == 429 and response.get_json()['code'] == 'account_locked'


def test_ip_lockout_needs_more_failures_and_expires(workers):
    """A few typos behind a shared office address do not lock everyone out;
    an address trying many usernames is locked."""
    first, _ = workers
    # The default limit is 20; a smaller one keeps the test under the login
    # rate limit (10 requests a minute per address)
    first.config['LOGIN_MAX_FAILURES_PER_IP'] = 6
    client = first.test_client()
    for n in range(4):
        _login(client, username=f'typo{n}', password='wrong', ip='10.9.9.9')
    assert _login(client, ip='10.9.9.9').status_code == 200
    for n in range(2):
        _login(client, username=f'guess{n}', password='wrong', ip='10.9.9.9')
    blocked = _login(client, username='manager', ip='10.9.9.9')
    assert blocked.status_code == 429 and blocked.get_json()['code'] == 'ip_locked'
    assert _login(client, username='manager', ip='10.1.1.1').status_code == 200
    with first.app_context():
        db.session.get(IpLockout, '10.9.9.9').locked_until = datetime.utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert _login(client, username='manager', ip='10.9.9.9').status_code == 200


# ---------------------------------------------------------------- sessions

def test_session_limit_closes_oldest(client, app):
    tokens = [_login(client).get_json() for _ in range(4)]
    oldest, newest = tokens[0], tokens[-1]
    assert client.get(PROTECTED, headers=_bearer(oldest['access_token'])).status_code == 401
    assert client.post(REFRESH, headers=_bearer(oldest['refresh_token'])).status_code == 401
    listing = client.get('/api/v1/auth/sessions', headers=_bearer(newest['access_token'])).get_json()
    assert listing['total_sessions'] == 3
    assert {s['ip_address'] for s in listing['active_sessions']} == {'10.0.0.1'}
    assert sum(s['is_current'] for s in listing['active_sessions']) == 1


def test_terminate_session_invalidates_its_tokens(client):
    victim = _login(client).get_json()
    current = _login(client).get_json()
    session_id = victim['session_info']['session_id']
    response = client.delete(f'/api/v1/auth/sessions/{session_id}', headers=_bearer(current['access_token']))
    assert response.status_code == 200
    assert client.get(PROTECTED, headers=_bearer(victim['access_token'])).status_code == 401
    assert client.get(PROTECTED, headers=_bearer(current['access_token'])).status_code == 200


def test_cannot_terminate_another_users_session(client):
    other = _login(client, 'clerk').get_json()
    admin = _login(client).get_json()
    response = client.delete(f"/api/v1/auth/sessions/{other['session_info']['session_id']}",
                             headers=_bearer(admin['access_token']))
    assert response.status_code == 404
    assert client.get('/api/v1/auth/me', headers=_bearer(other['access_token'])).status_code == 200


def test_password_change_closes_all_sessions(client, app):
    tokens = _login(client).get_json()
    response = client.put('/api/v1/auth/change-password', headers=_bearer(tokens['access_token']),
                          json={'current_password': PASSWORD, 'new_password': 'N3w!Password'})
    assert response.status_code == 200
    assert UserSession.query.filter(UserSession.revoked_at.is_(None)).count() == 0
    assert client.post(REFRESH, headers=_bearer(tokens['refresh_token'])).status_code == 401


# ---------------------------------------------------------------- password reset

@pytest.fixture
def sent_tokens(monkeypatch):
    sent = []
    monkeypatch.setattr(auth_module, 'send_password_reset_email',
                        lambda email, name, token: sent.append(token) or True)
    monkeypatch.setattr(auth_module, 'send_password_reset_confirmation', lambda *a: True)
    return sent


def _forgot(client, email='admin@test.org'):
    return client.post('/api/v1/auth/forgot-password', json={'email': email})


def _reset(client, token, password='R3set!Password'):
    return client.post('/api/v1/auth/reset-password', json={'token': token, 'new_password': password})


def test_reset_token_is_stored_hashed_and_single_use(client, sent_tokens):
    assert _forgot(client).status_code == 200
    token = sent_tokens[-1]
    assert db.session.get(PasswordResetToken, token) is None  # not stored in plain text
    assert PasswordResetToken.query.count() == 1

    assert _reset(client, token).status_code == 200
    assert _login(client, password='R3set!Password').status_code == 200
    assert _reset(client, token, 'An0ther!Password').status_code == 400


def test_new_reset_request_invalidates_previous_token(client, sent_tokens):
    _forgot(client)
    _forgot(client)
    first, second = sent_tokens
    assert _reset(client, first).status_code == 400
    assert _reset(client, second).status_code == 200


def test_expired_reset_token_rejected(client, sent_tokens):
    _forgot(client)
    PasswordResetToken.query.one().expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.session.commit()
    response = _reset(client, sent_tokens[-1])
    assert response.status_code == 400 and 'expired' in response.get_json()['message']


def test_reset_works_on_another_worker(workers, monkeypatch, sent_tokens):
    first, second = workers
    assert _forgot(first.test_client()).status_code == 200
    assert _reset(second.test_client(), sent_tokens[-1]).status_code == 200


def test_reset_request_limit(client, sent_tokens):
    for _ in range(3):
        assert _forgot(client, 'nobody@test.org').status_code == 200
    assert _forgot(client, 'nobody@test.org').status_code == 429
    assert sent_tokens == []  # unknown email: nothing sent, same response
