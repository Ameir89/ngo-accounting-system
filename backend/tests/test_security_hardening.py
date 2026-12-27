# backend/tests/test_security_hardening.py
"""Phase 7: the open findings of docs/security-guide.md section 12.

- user_admin cannot escalate privileges (gap 3)
- attachments follow the unit data scope (gap 4)
- reversals need a second person (gap 5)
- forced change of administrator-set passwords, admin unlock (gap 8)
- the audit log is append-only in the database (gap 9)
- no raw exception text in responses (gap 10)
- sessions last as long as refresh tokens (gap 12)
- 2FA key rotation (gap 13)
- tokens issued right after a revocation are valid (gap 17, Phase 8)
- the anonymous health check says little (gap 14)
"""
import io
import json
from datetime import timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from models import db, AuditLog, OrgUnit, OrganizationSettings, Project, Role, User, UserSession
from services import session_service, two_factor_service
from tests.conftest import PASSWORD, account_id, entry_payload

API = '/api/v1'
NEW_PASSWORD = 'An0ther!Passw0rd'


def _ok(response, status=200):
    assert response.status_code == status, response.get_json()
    return response.get_json()


def _assert_download(response):
    """A file download succeeded; close it so the streamed file handle is released."""
    try:
        assert response.status_code == 200
    finally:
        response.close()


def _user(username):
    return User.query.filter_by(username=username).one()


# ============================================================ gap 3: privilege escalation

@pytest.fixture
def helpdesk(client, login):
    """A user administrator who is not a full administrator."""
    permissions = ['user_read', 'user_create', 'user_update', 'user_admin', 'journal_read']
    role = Role(name='Helpdesk', description='Manages accounts', permissions=json.dumps(permissions))
    db.session.add(role)
    db.session.flush()
    user = User(username='helpdesk', email='helpdesk@test.org', first_name='Help', last_name='Desk',
                role_id=role.id, password=_user('admin').password, is_active=True)
    db.session.add(user)
    db.session.commit()
    return login('helpdesk')


def _role_id(name):
    return Role.query.filter_by(name=name).one().id


def test_user_admin_cannot_grant_what_they_do_not_hold(client, helpdesk):
    for permissions in (['*'], ['journal_post'], ['user_read', 'system_admin']):
        refused = client.post(f'{API}/users/roles', headers=helpdesk,
                              json={'name': f'Role {permissions[-1]}', 'permissions': permissions})
        assert refused.status_code == 403 and refused.get_json()['code'] == 'privilege_escalation'
    unknown = client.post(f'{API}/users/roles', headers=helpdesk,
                          json={'name': 'Typo', 'permissions': ['journal_raed']})
    assert unknown.status_code == 400 and unknown.get_json()['unknown_permissions'] == ['journal_raed']
    _ok(client.post(f'{API}/users/roles', headers=helpdesk,
                    json={'name': 'Readers', 'permissions': ['journal_read', 'user_read']}), 201)

    # Nor widen an existing role, or touch one stronger than them
    readers = Role.query.filter_by(name='Readers').one()
    assert client.put(f'{API}/users/roles/{readers.id}', headers=helpdesk,
                      json={'permissions': ['journal_read', 'journal_post']}).status_code == 403
    assert json.loads(db.session.get(Role, readers.id).permissions) == ['journal_read', 'user_read']
    assert client.put(f"{API}/users/roles/{_role_id('Financial Manager')}", headers=helpdesk,
                      json={'description': 'x'}).status_code == 403
    assert client.put(f"{API}/users/roles/{_role_id('Financial Manager')}/two-factor", headers=helpdesk,
                      json={'required': False}).status_code == 403


def test_user_admin_cannot_create_or_take_over_stronger_accounts(client, helpdesk, login):
    new_admin = {'username': 'mallory', 'email': 'mallory@test.org', 'password': PASSWORD,
                 'first_name': 'Mal', 'last_name': 'Lory', 'role_id': _role_id('Administrator')}
    assert client.post(f'{API}/users', headers=helpdesk, json=new_admin).status_code == 403
    assert User.query.filter_by(username='mallory').first() is None

    admin = _user('admin')
    clerk = _user('clerk')
    # Promote someone (or themselves) to Administrator
    assert client.put(f'{API}/users/{clerk.id}', headers=helpdesk,
                      json={'role_id': _role_id('Administrator')}).status_code == 403
    assert client.put(f"{API}/users/{_user('helpdesk').id}", headers=helpdesk,
                      json={'role_id': _role_id('Administrator')}).status_code == 403
    # Take over the administrator: e-mail, password, 2FA, deactivation
    assert client.put(f'{API}/users/{admin.id}', headers=helpdesk,
                      json={'email': 'evil@test.org'}).status_code == 403
    assert client.post(f'{API}/users/{admin.id}/reset-password', headers=helpdesk).status_code == 403
    assert client.post(f'{API}/users/{admin.id}/two-factor/reset', headers=helpdesk).status_code == 403
    assert client.put(f'{API}/users/{admin.id}', headers=helpdesk, json={'is_active': False}).status_code == 403
    assert db.session.get(User, admin.id).email != 'evil@test.org'

    # Accounts within their own permissions remain manageable
    readers = _ok(client.post(f'{API}/users/roles', headers=helpdesk,
                              json={'name': 'Readers', 'permissions': ['journal_read']}), 201)
    _ok(client.post(f'{API}/users', headers=helpdesk, json={**new_admin, 'role_id': readers['id']}), 201)

    # A full administrator still can do everything
    full = login('admin')
    _ok(client.put(f'{API}/users/{clerk.id}', headers=full, json={'role_id': _role_id('Auditor')}))


def test_unit_scoped_user_cannot_widen_their_scope(client, login):
    unit = OrgUnit(code='N', name='North')
    db.session.add(unit)
    db.session.flush()
    role = Role.query.filter_by(name='Financial Manager').one()
    role.permissions = json.dumps(json.loads(role.permissions) + ['org_unit_manage'])
    manager = _user('manager')
    manager.org_unit_id, manager.data_scope = unit.id, 'unit'
    db.session.commit()
    headers = login('manager')
    refused = client.put(f'{API}/governance/users/{manager.id}/scope', headers=headers, json={'data_scope': 'all'})
    assert refused.status_code == 403
    assert db.session.get(User, manager.id).data_scope == 'unit'


# ============================================================ gap 4: attachments and data scope

def test_attachments_follow_the_data_scope(client, login):
    settings = OrganizationSettings.query.first()
    settings.attachment_required_types = ''
    north, south = OrgUnit(code='N', name='North'), OrgUnit(code='S', name='South')
    db.session.add_all([north, south])
    db.session.flush()
    north_project = Project.query.filter_by(code='CC1-P001').one()
    north_project.org_unit_id = north.id
    south_project = Project(code='CC1-P002', name='South', cost_center_id=north_project.cost_center_id,
                            org_unit_id=south.id)
    db.session.add(south_project)
    db.session.commit()

    manager = login('manager')
    entries = {}
    for name, project in (('north', north_project), ('south', south_project)):
        lines = [{'account_id': account_id('5410'), 'debit_amount': 10, 'credit_amount': 0,
                  'project_id': project.id},
                 {'account_id': account_id('1111'), 'debit_amount': 0, 'credit_amount': 10}]
        entries[name] = _ok(client.post(f'{API}/journal-entries', headers=manager, json=entry_payload(lines)), 201)
    attachments = {}
    for name, entry in entries.items():
        attachments[name] = _ok(client.post(f'{API}/attachments', headers=manager,
                                            content_type='multipart/form-data', data={
                                                'entity_type': 'journal_entry', 'entity_id': str(entry['id']),
                                                'file': (io.BytesIO(b'%PDF-1.4 evidence'), f'{name}.pdf')}), 201)

    accountant = _user('accountant')
    accountant.org_unit_id, accountant.data_scope = north.id, 'unit'
    db.session.commit()
    scoped = login('accountant')

    listed = _ok(client.get(f"{API}/attachments?entity_type=journal_entry&entity_id={entries['north']['id']}",
                            headers=scoped))
    assert [a['filename'] for a in listed['attachments']] == ['north.pdf']
    _assert_download(client.get(f"{API}/attachments/{attachments['north']['id']}/download", headers=scoped))
    # The other unit's entry and file are not revealed
    assert client.get(f"{API}/attachments?entity_type=journal_entry&entity_id={entries['south']['id']}",
                      headers=scoped).status_code == 404
    assert client.get(f"{API}/attachments/{attachments['south']['id']}/download", headers=scoped).status_code == 404
    upload = client.post(f'{API}/attachments', headers=scoped, content_type='multipart/form-data', data={
        'entity_type': 'journal_entry', 'entity_id': str(entries['south']['id']),
        'file': (io.BytesIO(b'%PDF-1.4 x'), 'x.pdf')})
    assert upload.status_code == 404
    # An organization-wide user still sees both
    _assert_download(client.get(f"{API}/attachments/{attachments['south']['id']}/download", headers=manager))


# ============================================================ gap 5: reversals

def _segregation(on):
    OrganizationSettings.query.first().enforce_segregation_of_duties = on
    db.session.commit()


def test_rejected_reversal_can_be_resubmitted_or_deleted(client, login, create_entry):
    admin, manager = login('admin'), login('manager')
    original = create_entry(headers=admin, post=True)
    pending = _ok(client.post(f"{API}/journal-entries/{original['id']}/reverse", headers=admin,
                              json={'reason': 'duplicate'}), 201)
    _ok(client.post(f"{API}/journal-entries/{pending['id']}/reject", headers=manager, json={'reason': 'not needed'}))
    # Its lines cannot be edited, but it can be sent again or dropped
    assert client.put(f"{API}/journal-entries/{pending['id']}", headers=admin,
                      json=entry_payload([])).status_code == 400
    _ok(client.post(f"{API}/journal-entries/{pending['id']}/submit", headers=admin))
    _ok(client.post(f"{API}/journal-entries/{pending['id']}/reject", headers=manager, json={'reason': 'no'}))
    _ok(client.delete(f"{API}/journal-entries/{pending['id']}", headers=admin))
    # ...after which the original can be reversed again
    _ok(client.post(f"{API}/journal-entries/{original['id']}/reverse", headers=admin,
                    json={'reason': 'duplicate'}), 201)


def test_reversal_posts_at_once_without_segregation_of_duties(client, login, create_entry):
    admin = login('admin')
    original = create_entry(headers=admin, post=True)
    _segregation(False)
    reversal = _ok(client.post(f"{API}/journal-entries/{original['id']}/reverse", headers=admin,
                               json={'reason': 'duplicate'}), 201)
    assert reversal['pending_review'] is False and reversal['is_posted'] is True


# ============================================================ gap 8: temporary passwords

def _login_raw(client, username, password, ip='10.0.0.1'):
    return client.post(f'{API}/auth/login', json={'username': username, 'password': password},
                       environ_base={'REMOTE_ADDR': ip})


def test_temporary_password_must_be_changed(client, login):
    admin = login('admin')
    clerk = _user('clerk')
    temporary = _ok(client.post(f'{API}/users/{clerk.id}/reset-password', headers=admin))['temporary_password']

    response = _login_raw(client, 'clerk', temporary)
    body = _ok(response)
    assert body['user']['password_change_required'] is True
    headers = {'Authorization': f"Bearer {body['access_token']}"}
    blocked = client.get(f'{API}/journal-entries', headers=headers)
    assert blocked.status_code == 403 and blocked.get_json()['code'] == 'password_change_required'
    me = _ok(client.get(f'{API}/auth/me', headers=headers))
    assert me['user']['password_change_required'] is True

    _ok(client.post(f'{API}/auth/change-password', headers=headers,
                    json={'current_password': temporary, 'new_password': NEW_PASSWORD}))
    assert db.session.get(User, clerk.id).must_change_password is False
    again = _ok(_login_raw(client, 'clerk', NEW_PASSWORD))
    assert again['user']['password_change_required'] is False
    assert client.get(f'{API}/journal-entries',
                      headers={'Authorization': f"Bearer {again['access_token']}"}).status_code == 200


def test_new_accounts_change_the_administrator_chosen_password(client, login):
    admin = login('admin')
    _ok(client.post(f'{API}/users', headers=admin, json={
        'username': 'newbie', 'email': 'newbie@test.org', 'password': PASSWORD, 'first_name': 'New',
        'last_name': 'Bie', 'role_id': _role_id('Auditor')}), 201)
    assert _user('newbie').must_change_password is True
    _ok(client.post(f'{API}/users', headers=admin, json={
        'username': 'service', 'email': 'service@test.org', 'password': PASSWORD, 'first_name': 'Ser',
        'last_name': 'Vice', 'role_id': _role_id('Auditor'), 'must_change_password': False}), 201)
    assert _user('service').must_change_password is False


def test_administrator_unlocks_an_account(client, login):
    admin = login('admin')
    for n in range(5):
        _login_raw(client, 'clerk', 'wrong', ip=f'10.5.5.{n}')
    assert _login_raw(client, 'clerk', PASSWORD).status_code == 429
    clerk = _user('clerk')
    detail = _ok(client.get(f'{API}/users/{clerk.id}', headers=admin))
    assert detail['user']['account_info']['locked_until']
    unlocked = _ok(client.post(f'{API}/users/{clerk.id}/unlock', headers=admin))
    assert unlocked['was_locked'] is True
    assert _login_raw(client, 'clerk', PASSWORD).status_code == 200
    assert AuditLog.query.filter_by(action='ACCOUNT_UNLOCKED', record_id=clerk.id).count() == 1


# ============================================================ gap 9: append-only audit log

def test_audit_log_rejects_update_and_delete(login):
    login('admin')  # writes LOGIN_SUCCESS
    row = AuditLog.query.first()
    assert row is not None
    for statement in ("UPDATE audit_logs SET action = 'X' WHERE id = :id",
                      "DELETE FROM audit_logs WHERE id = :id"):
        with pytest.raises(DatabaseError, match='append-only'):
            db.session.execute(text(statement), {'id': row.id})
        db.session.rollback()
    assert db.session.get(AuditLog, row.id).action == 'LOGIN_SUCCESS'


# ============================================================ gap 10: no raw error text

def test_unexpected_errors_do_not_leak_their_text(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('SELECT secret FROM users -- internal detail')
    monkeypatch.setattr(session_service, 'get_lockout', broken)
    response = _login_raw(client, 'admin', PASSWORD)
    assert response.status_code == 500
    assert 'secret' not in response.get_data(as_text=True)


def test_import_errors_do_not_leak_their_text(client, login, monkeypatch):
    from services import data_exchange_service as module

    def broken(*args, **kwargs):
        raise RuntimeError('/srv/app/secret/path.py exploded')
    monkeypatch.setattr(module.pd, 'read_csv', broken)
    response = client.post(f'{API}/data-exchange/import/accounts', headers=login('admin'),
                           content_type='multipart/form-data',
                           data={'file': (io.BytesIO(b'code,name\n1,x\n'), 'accounts.csv')})
    assert response.status_code in (400, 500)
    assert 'secret' not in response.get_data(as_text=True)


# ============================================================ gap 12: session lifetime

def test_sessions_last_as_long_as_refresh_tokens(app, login):
    login('admin')
    session = UserSession.query.order_by(UserSession.created_at.desc()).first()
    lifetime = session.expires_at - session.created_at
    assert abs(lifetime - app.config['JWT_REFRESH_TOKEN_EXPIRES']) < timedelta(seconds=5)


# ============================================================ gap 13: 2FA key rotation

def test_two_factor_key_rotation(app):
    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    app.config['TWO_FACTOR_ENCRYPTION_KEY'] = old_key
    user = _user('accountant')
    secret = pyotp.random_base32()
    user.two_factor_secret = two_factor_service._encrypt(secret)
    db.session.commit()

    app.config['TWO_FACTOR_ENCRYPTION_KEY'] = new_key
    app.config['TWO_FACTOR_PREVIOUS_KEYS'] = old_key
    assert two_factor_service._decrypt(user.two_factor_secret) == secret  # old key still readable
    rotated, unreadable = two_factor_service.rotate_secrets()
    db.session.commit()
    assert (rotated, unreadable) == (1, 0)

    app.config['TWO_FACTOR_PREVIOUS_KEYS'] = ''
    assert two_factor_service._decrypt(db.session.get(User, user.id).two_factor_secret) == secret


# ============================================================ gap 14: health check

def test_anonymous_health_check_is_minimal(client):
    body = _ok(client.get('/health'))
    assert body['status'] == 'healthy' and body['database'] == 'connected'
    assert 'system' not in body and 'version' not in body
    detailed = _ok(client.get('/health', headers={'Authorization': 'Bearer testing-metrics-token'}))
    assert 'cpu_usage' in detailed['system'] and detailed['version']


# ============================================================ gap 17: revocation timing (Phase 8)

def test_login_in_the_same_second_as_a_revocation_works(client, login):
    """Tokens carry a microsecond issue time, so signing in again right after
    "log out everywhere" works, while the older tokens stay revoked."""
    old = login('accountant')
    _ok(client.post(f'{API}/auth/logout-all', headers=old))
    fresh = login('accountant')
    assert client.get(f'{API}/journal-entries', headers=fresh).status_code == 200
    assert client.get(f'{API}/journal-entries', headers=old).status_code == 401
