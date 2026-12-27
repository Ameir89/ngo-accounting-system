# backend/services/token_service.py
"""JWT revocation backed by the database.

Database storage (not process memory) makes revocation consistent across
Gunicorn workers and restarts.
"""
import time
from utils.clock import utcnow
from datetime import datetime, timezone

ISSUED_AT_CLAIM = 'iat_us'  # microseconds since the epoch, UTC

from models import db, TokenBlocklist, UserTokenRevocation
from services.session_service import is_session_revoked


def _utc_naive(timestamp):
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).replace(tzinfo=None)


def issue_time_claim():
    """Added to every token (app.py additional_claims_loader)."""
    return {ISSUED_AT_CLAIM: time.time_ns() // 1000}


def revoke_token(jwt_payload, commit=True):
    """Revoke a single token (by jti)."""
    jti = jwt_payload.get('jti')
    if not jti or TokenBlocklist.query.filter_by(jti=jti).first():
        return
    db.session.add(TokenBlocklist(
        jti=jti,
        token_type=jwt_payload.get('type', 'access'),
        user_id=int(jwt_payload['sub']),
        expires_at=_utc_naive(jwt_payload['exp']),
    ))
    if commit:
        db.session.commit()


def revoke_all_user_tokens(user_id, commit=True):
    """Invalidate every token issued to the user up to now."""
    now = utcnow()
    revocation = db.session.get(UserTokenRevocation, int(user_id))
    if revocation:
        revocation.revoked_before = now
    else:
        db.session.add(UserTokenRevocation(user_id=int(user_id), revoked_before=now))
    if commit:
        db.session.commit()


def is_token_revoked(jwt_payload):
    """Callback for JWTManager.token_in_blocklist_loader."""
    jti = jwt_payload.get('jti')
    if jti and TokenBlocklist.query.filter_by(jti=jti).first():
        return True

    # Closing a session (logout, session limit, terminate) invalidates its tokens.
    if is_session_revoked(jwt_payload.get('session_id')):
        return True

    try:
        user_id = int(jwt_payload.get('sub'))
    except (TypeError, ValueError):
        return True
    revocation = db.session.get(UserTokenRevocation, user_id)
    if revocation is None:
        return False
    issued_us = jwt_payload.get(ISSUED_AT_CLAIM)
    if isinstance(issued_us, int):
        # Microsecond issue time: only tokens issued before the revocation
        return _utc_naive(issued_us / 1_000_000) < revocation.revoked_before
    if 'iat' in jwt_payload:
        # Older tokens carry only "iat" (1-second resolution): a token issued
        # in the same second as the revocation counts as revoked.
        return _utc_naive(jwt_payload['iat']) <= revocation.revoked_before
    return False


def purge_expired_tokens():
    """Delete blocklist rows whose token has expired anyway. Returns the count."""
    count = TokenBlocklist.query.filter(TokenBlocklist.expires_at < utcnow()).delete()
    db.session.commit()
    return count
