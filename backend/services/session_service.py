# backend/services/session_service.py
"""Login sessions, failed-attempt lockout and password-reset tokens.

Everything is stored in the database so that all Gunicorn workers see the same
state and nothing is lost on restart.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from models import db, UserSession, LoginAttempt, IpLockout, PasswordResetToken

MAX_LOGIN_ATTEMPTS = 5
ATTEMPT_WINDOW = timedelta(minutes=15)
LOCKOUT_DURATION = timedelta(minutes=30)
MAX_RESET_REQUESTS_PER_HOUR = 3
PASSWORD_RESET_EXPIRY = timedelta(minutes=60)
MAX_SESSIONS_PER_USER = 3
SESSION_LIFETIME = timedelta(days=30)  # same as the refresh token


# Lockout

def get_lockout(ip_address):
    """Return locked_until if the IP is locked now, else None."""
    lock = db.session.get(IpLockout, ip_address)
    if lock and lock.locked_until > datetime.utcnow():
        return lock.locked_until
    return None


def record_failed_login(ip_address, username=None):
    """Record a failure and lock the IP once the limit is reached.
    Commits, so the attempt is kept even if the request then fails."""
    now = datetime.utcnow()
    db.session.add(LoginAttempt(kind='login', ip_address=ip_address,
                                username=(username or '')[:100], attempted_at=now))
    db.session.flush()
    recent = LoginAttempt.query.filter(
        LoginAttempt.kind == 'login',
        LoginAttempt.ip_address == ip_address,
        LoginAttempt.attempted_at > now - ATTEMPT_WINDOW,
    ).count()
    if recent >= MAX_LOGIN_ATTEMPTS:
        lock = db.session.get(IpLockout, ip_address)
        if lock:
            lock.locked_until = now + LOCKOUT_DURATION
        else:
            db.session.add(IpLockout(ip_address=ip_address, locked_until=now + LOCKOUT_DURATION))
    db.session.commit()


def clear_failed_logins(ip_address):
    LoginAttempt.query.filter_by(kind='login', ip_address=ip_address).delete()
    IpLockout.query.filter_by(ip_address=ip_address).delete()


# Sessions

def create_session(user_id, ip_address, user_agent):
    """Open a session, closing the oldest ones beyond MAX_SESSIONS_PER_USER.
    Does not commit."""
    now = datetime.utcnow()
    active = active_sessions_query(user_id).order_by(UserSession.created_at.asc()).all()
    for old in active[:max(0, len(active) - MAX_SESSIONS_PER_USER + 1)]:
        old.revoked_at = now
    session = UserSession(
        id=secrets.token_urlsafe(32),
        user_id=user_id,
        ip_address=ip_address,
        user_agent=(user_agent or '')[:200],
        created_at=now,
        last_activity=now,
        expires_at=now + SESSION_LIFETIME,
    )
    db.session.add(session)
    return session


def active_sessions_query(user_id):
    return UserSession.query.filter(
        UserSession.user_id == int(user_id),
        UserSession.revoked_at.is_(None),
        UserSession.expires_at > datetime.utcnow(),
    )


def get_active_session(session_id, user_id):
    if not session_id:
        return None
    return active_sessions_query(user_id).filter(UserSession.id == session_id).first()


def is_session_revoked(session_id):
    """Used on every request: a token whose session was closed is invalid.
    Tokens without a session id (older tokens) are not affected."""
    if not session_id:
        return False
    session = db.session.get(UserSession, session_id)
    return session is None or session.revoked_at is not None


def touch_session(session):
    session.last_activity = datetime.utcnow()


def revoke_session(session_id, commit=False):
    session = db.session.get(UserSession, session_id) if session_id else None
    if session and session.revoked_at is None:
        session.revoked_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return session


def revoke_user_sessions(user_id, except_session_id=None):
    """Close every open session of the user. Returns how many. Does not commit."""
    now = datetime.utcnow()
    count = 0
    for session in active_sessions_query(user_id).all():
        if session.id != except_session_id:
            session.revoked_at = now
            count += 1
    return count


# Password reset

def _hash_token(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def reset_requests_exceeded(ip_address):
    since = datetime.utcnow() - timedelta(hours=1)
    count = LoginAttempt.query.filter(
        LoginAttempt.kind == 'reset',
        LoginAttempt.ip_address == ip_address,
        LoginAttempt.attempted_at > since,
    ).count()
    return count >= MAX_RESET_REQUESTS_PER_HOUR


def record_reset_request(ip_address):
    db.session.add(LoginAttempt(kind='reset', ip_address=ip_address))


def create_reset_token(user_id, ip_address):
    """Return the plain token (sent by email); only its hash is stored.
    Earlier unused tokens of the user stop working. Does not commit."""
    now = datetime.utcnow()
    PasswordResetToken.query.filter(
        PasswordResetToken.user_id == user_id,
        PasswordResetToken.used_at.is_(None),
    ).update({'used_at': now}, synchronize_session=False)
    token = secrets.token_urlsafe(32)
    db.session.add(PasswordResetToken(
        token_hash=_hash_token(token),
        user_id=user_id,
        ip_address=ip_address,
        created_at=now,
        expires_at=now + PASSWORD_RESET_EXPIRY,
    ))
    return token


def find_reset_token(token):
    """Return (row, error). error is 'invalid' or 'expired'."""
    row = db.session.get(PasswordResetToken, _hash_token(token or ''))
    if row is None or row.used_at is not None:
        return None, 'invalid'
    if row.expires_at <= datetime.utcnow():
        return row, 'expired'
    return row, None


# Housekeeping

def purge_expired_auth_state():
    """Delete rows that no longer matter. Returns the number deleted."""
    now = datetime.utcnow()
    deleted = 0
    deleted += LoginAttempt.query.filter(LoginAttempt.attempted_at < now - timedelta(days=1)).delete()
    deleted += IpLockout.query.filter(IpLockout.locked_until < now).delete()
    deleted += PasswordResetToken.query.filter(PasswordResetToken.expires_at < now).delete()
    deleted += UserSession.query.filter(UserSession.expires_at < now).delete()
    db.session.commit()
    return deleted
