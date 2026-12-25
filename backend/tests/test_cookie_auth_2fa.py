# backend/tests/test_cookie_auth_2fa.py
"""Phase 5: httpOnly cookie sessions with CSRF, and two-factor authentication."""
import json

import pyotp
import pytest

from models import db, User, Role
from services import two_factor_service
from tests.conftest import PASSWORD

LOGIN = '/api/v1/auth/login'


@pytest.fixture
def cookie_app(app):
    """Browser mode: tokens only in cookies, never in the JSON body."""
    app.config['AUTH_TOKENS_IN_BODY'] = False
    return app


class FakeClock:
    def __init__(self, start=1_800_000_000):
        self.now = float(start)

    def time(self):
        return self.now

    def advance(self, seconds=30):
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(two_factor_service, 'time', fake)
    return fake


def _code(secret, clock):
    return pyotp.TOTP(secret).at(clock.time())


def _cookie(client, name, path='/'):
    cookie = client.get_cookie(name, path=path)
    return cookie.value if cookie else None


def _set_cookie_headers(response):
    return response.headers.getlist('Set-Cookie')


# ---------------------------------------------------------------------------
# Cookie sessions and CSRF
# ---------------------------------------------------------------------------

def test_login_sets_httponly_cookies_and_keeps_tokens_out_of_the_body(cookie_app):
    client = cookie_app.test_client()
    response = client.post(LOGIN, json={'username': 'admin', 'password': PASSWORD})
    assert response.status_code == 200
    body = response.get_json()
    assert 'access_token' not in body and 'refresh_token' not in body
    cookies = _set_cookie_headers(response)
    access = next(c for c in cookies if c.startswith('access_token_cookie='))
    refresh = next(c for c in cookies if c.startswith('refresh_token_cookie='))
    csrf = next(c for c in cookies if c.startswith('csrf_access_token='))
    assert 'HttpOnly' in access and 'HttpOnly' in refresh
    assert 'HttpOnly' not in csrf  # the page must read it to echo it
    assert 'SameSite=Lax' in access
    assert 'Path=/api/v1/auth/' in refresh  # only sent to the auth endpoints


def test_cookie_session_needs_csrf_header_for_state_changes(cookie_app):
    client = cookie_app.test_client()
    client.post(LOGIN, json={'username': 'admin', 'password': PASSWORD})

    # Reads work with the cookie alone
    assert client.get('/api/v1/auth/me').status_code == 200
    assert client.get('/api/v1/accounts').status_code == 200

    # A cross-site form post would carry the cookie but not the header
    payload = {'code': 'CC9', 'name': 'Forged'}
    assert client.post('/api/v1/cost-centers', json=payload).status_code == 401
    assert client.post('/api/v1/cost-centers', json=payload,
                       headers={'X-CSRF-TOKEN': 'wrong'}).status_code == 401

    csrf = _cookie(client, 'csrf_access_token')
    response = client.post('/api/v1/cost-centers', json=payload, headers={'X-CSRF-TOKEN': csrf})
    assert response.status_code in (200, 201), response.get_json()


def test_refresh_from_cookie_needs_the_refresh_csrf_token(cookie_app):
    client = cookie_app.test_client()
    client.post(LOGIN, json={'username': 'admin', 'password': PASSWORD})
    assert client.post('/api/v1/auth/refresh').status_code == 401

    response = client.post('/api/v1/auth/refresh',
                           headers={'X-CSRF-TOKEN': _cookie(client, 'csrf_refresh_token')})
    assert response.status_code == 200
    assert 'access_token' not in response.get_json()
    assert any(c.startswith('access_token_cookie=') for c in _set_cookie_headers(response))


def test_logout_clears_cookies_and_ends_the_session(cookie_app):
    client = cookie_app.test_client()
    client.post(LOGIN, json={'username': 'admin', 'password': PASSWORD})
    old_access = _cookie(client, 'access_token_cookie', path='/api/')

    response = client.post('/api/v1/auth/logout',
                           headers={'X-CSRF-TOKEN': _cookie(client, 'csrf_access_token')})
    assert response.status_code == 200
    assert _cookie(client, 'access_token_cookie', path='/api/') is None
    assert client.get('/api/v1/auth/me').status_code == 401

    # The old token is revoked, not only forgotten by the browser
    replay = cookie_app.test_client()
    assert replay.get('/api/v1/auth/me',
                      headers={'Authorization': f'Bearer {old_access}'}).status_code == 401


def test_logout_without_a_valid_token_still_clears_cookies(cookie_app):
    client = cookie_app.test_client()
    response = client.post('/api/v1/auth/logout')
    assert response.status_code == 200
    assert any(c.startswith('access_token_cookie=;') for c in _set_cookie_headers(response))


def test_bearer_header_takes_precedence_over_cookies(app, login):
    client = app.test_client()
    client.post(LOGIN, json={'username': 'admin', 'password': PASSWORD})  # admin cookies
    clerk = login('clerk')
    # The explicit header wins: the clerk may not create cost centers
    response = client.post('/api/v1/cost-centers', json={'code': 'CC8', 'name': 'X'}, headers=clerk)
    assert response.status_code == 403


def test_cors_allows_credentials_only_for_listed_origins(app):
    client = app.test_client()
    allowed = client.options('/api/v1/auth/login', headers={
        'Origin': 'http://localhost:3000', 'Access-Control-Request-Method': 'POST'})
    assert allowed.headers.get('Access-Control-Allow-Origin') == 'http://localhost:3000'
    assert allowed.headers.get('Access-Control-Allow-Credentials') == 'true'
    denied = client.options('/api/v1/auth/login', headers={
        'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST'})
    assert 'Access-Control-Allow-Origin' not in denied.headers


# ---------------------------------------------------------------------------
# Two-factor authentication
# ---------------------------------------------------------------------------

def _enable_2fa(client, headers, clock):
    setup = client.post('/api/v1/auth/2fa/setup', headers=headers)
    assert setup.status_code == 200, setup.get_json()
    data = setup.get_json()
    assert data['otpauth_uri'].startswith('otpauth://totp/')
    assert data['qr_code'].startswith('data:image/png;base64,')
    secret = data['secret']
    assert client.post('/api/v1/auth/2fa/enable', json={'code': '000000'},
                       headers=headers).status_code == 400
    enabled = client.post('/api/v1/auth/2fa/enable', json={'code': _code(secret, clock)}, headers=headers)
    assert enabled.status_code == 200, enabled.get_json()
    codes = enabled.get_json()['recovery_codes']
    assert len(codes) == 10
    return secret, codes


def test_two_factor_login_flow(app, client, login, clock):
    secret, _ = _enable_2fa(client, login('accountant'), clock)

    user = User.query.filter_by(username='accountant').one()
    assert user.two_factor_enabled
    assert secret not in (user.two_factor_secret or '')  # encrypted at rest

    challenge = client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD})
    body = challenge.get_json()
    assert challenge.status_code == 200 and body['requires_2fa'] is True
    assert 'user_id' not in body and 'access_token' not in body
    assert not any(c.startswith('access_token_cookie=') for c in _set_cookie_headers(challenge))

    # The code used to enable 2FA cannot be replayed
    replay = client.post('/api/v1/auth/login/2fa',
                         json={'mfa_token': body['mfa_token'], 'code': _code(secret, clock)})
    assert replay.status_code == 401

    assert client.post('/api/v1/auth/login/2fa',
                       json={'mfa_token': body['mfa_token'], 'code': '123456'}).status_code == 401
    assert client.post('/api/v1/auth/login/2fa',
                       json={'mfa_token': body['mfa_token'] + 'x',
                             'code': _code(secret, clock)}).status_code == 401

    clock.advance(30)
    done = client.post('/api/v1/auth/login/2fa',
                       json={'mfa_token': body['mfa_token'], 'code': _code(secret, clock)})
    assert done.status_code == 200, done.get_json()
    assert done.get_json()['user']['two_factor_enabled'] is True
    headers = {'Authorization': f"Bearer {done.get_json()['access_token']}"}
    assert client.get('/api/v1/accounts', headers=headers).status_code == 200


def test_recovery_code_works_once(client, login, clock):
    _, codes = _enable_2fa(client, login('accountant'), clock)

    def attempt(code):
        token = client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD}).get_json()['mfa_token']
        return client.post('/api/v1/auth/login/2fa', json={'mfa_token': token, 'recovery_code': code})

    assert attempt(codes[0].lower()).status_code == 200  # case and dash are forgiven
    assert attempt(codes[0]).status_code == 401
    status = client.get('/api/v1/auth/2fa', headers=login('admin'))
    assert status.status_code == 200


def test_disable_needs_password_and_code(client, login, clock):
    secret, _ = _enable_2fa(client, login('accountant'), clock)
    token = client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD}).get_json()['mfa_token']
    clock.advance(30)
    done = client.post('/api/v1/auth/login/2fa', json={'mfa_token': token, 'code': _code(secret, clock)})
    headers = {'Authorization': f"Bearer {done.get_json()['access_token']}"}

    clock.advance(30)
    assert client.post('/api/v1/auth/2fa/disable', json={'password': 'wrong', 'code': _code(secret, clock)},
                       headers=headers).status_code == 400
    assert client.post('/api/v1/auth/2fa/disable', json={'password': PASSWORD},
                       headers=headers).status_code == 400
    response = client.post('/api/v1/auth/2fa/disable', json={'password': PASSWORD, 'code': _code(secret, clock)},
                           headers=headers)
    assert response.status_code == 200
    assert client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD}).get_json().get('requires_2fa') is None


def test_role_can_require_two_factor(app, client, login, clock):
    role = Role.query.filter_by(name='Accountant').one()
    response = client.put(f'/api/v1/users/roles/{role.id}/two-factor', json={'required': True},
                          headers=login('admin'))
    assert response.status_code == 200
    assert response.get_json()['users_without_two_factor'] >= 1

    accountant = login('accountant')
    me = client.get('/api/v1/auth/me', headers=accountant).get_json()['user']
    assert me['two_factor_setup_required'] is True
    blocked = client.get('/api/v1/accounts', headers=accountant)
    assert blocked.status_code == 403
    assert blocked.get_json()['code'] == 'two_factor_setup_required'

    secret, _ = _enable_2fa(client, accountant, clock)
    assert client.get('/api/v1/accounts', headers=accountant).status_code == 200
    # A required 2FA cannot be switched off by the user
    clock.advance(30)
    assert client.post('/api/v1/auth/2fa/disable', json={'password': PASSWORD, 'code': _code(secret, clock)},
                       headers=accountant).status_code == 403


def test_admin_can_reset_a_users_two_factor(client, login, clock):
    accountant = login('accountant')
    _enable_2fa(client, accountant, clock)
    user = User.query.filter_by(username='accountant').one()

    assert client.post(f'/api/v1/users/{user.id}/two-factor/reset',
                       headers=login('manager')).status_code == 403
    response = client.post(f'/api/v1/users/{user.id}/two-factor/reset', headers=login('admin'))
    assert response.status_code == 200
    db.session.refresh(user)
    assert not user.two_factor_enabled and user.two_factor_secret is None
    # Their sessions were ended
    assert client.get('/api/v1/auth/me', headers=accountant).status_code == 401
    assert json.loads(client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD})
                      .get_data(as_text=True)).get('requires_2fa') is None


def test_mfa_token_dies_with_a_password_change(app, client, login, clock):
    _enable_2fa(client, login('accountant'), clock)
    token = client.post(LOGIN, json={'username': 'accountant', 'password': PASSWORD}).get_json()['mfa_token']
    user = User.query.filter_by(username='accountant').one()
    from werkzeug.security import generate_password_hash
    user.password = generate_password_hash('An0ther!Passw0rd')
    db.session.commit()
    assert two_factor_service.read_mfa_token(token) is None
