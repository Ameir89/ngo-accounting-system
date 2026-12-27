# backend/services/two_factor_service.py
"""Two-factor authentication with TOTP (RFC 6238) and recovery codes.

- The TOTP secret is encrypted at rest with Fernet. The key is
  TWO_FACTOR_ENCRYPTION_KEY or, when it is not set, one derived from
  SECRET_KEY. Key rotation (Phase 7): put the old keys in
  TWO_FACTOR_PREVIOUS_KEYS (comma-separated), deploy, then run
  ``python database_setup.py rotate-2fa-key`` to re-encrypt every secret with
  the new key; afterwards the old keys can be removed.
- Setup is two steps: ``begin_setup`` stores a *pending* secret and returns
  the provisioning URI and QR code; ``enable`` checks a code from the
  authenticator app before 2FA is switched on. Until then login is unchanged.
- A code is accepted once only: the time step of the last accepted code is
  stored, and codes for that step or earlier are refused (replay protection).
- Recovery codes are random, shown once, stored as password hashes, and each
  one works once.
- The login's password step and code step are linked by a short-lived signed
  ``mfa_token`` (itsdangerous), so the client never handles a user id.
"""
import base64
import hashlib
import io
import json
import secrets
import time
from datetime import datetime

import pyotp
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from models import db

RECOVERY_CODE_COUNT = 10
TOTP_INTERVAL = 30
VALID_WINDOW = 1  # accept the previous/next 30-second step for clock drift
MFA_TOKEN_SALT = 'mfa-login'


class TwoFactorError(ValueError):
    """A 2FA operation the user asked for cannot be done (bad code, wrong state)."""


# --------------------------------------------------------------------------
# Secret encryption
# --------------------------------------------------------------------------

def _as_fernet(key):
    return Fernet(key.encode() if isinstance(key, str) else key)


def _derived_fernet():
    derived = hashlib.sha256(('2fa:' + current_app.config['SECRET_KEY']).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def _fernet():
    """Encrypts with the current key; decrypts with it or any previous key
    (TWO_FACTOR_PREVIOUS_KEYS, and the SECRET_KEY-derived key used when no
    explicit key was set)."""
    key = current_app.config.get('TWO_FACTOR_ENCRYPTION_KEY')
    keys = [_as_fernet(key)] if key else [_derived_fernet()]
    previous = current_app.config.get('TWO_FACTOR_PREVIOUS_KEYS') or ''
    if isinstance(previous, str):
        previous = [k.strip() for k in previous.split(',') if k.strip()]
    keys.extend(_as_fernet(k) for k in previous)
    if key:
        keys.append(_derived_fernet())
    return MultiFernet(keys)


def rotate_secrets():
    """Re-encrypt every stored TOTP secret with the current key. Returns
    (rotated, unreadable): secrets no configured key can read are left as
    they are and counted, so those users need a 2FA reset. Does not commit."""
    from models import User
    fernet = _fernet()
    rotated = unreadable = 0
    for user in User.query.filter(db.or_(User.two_factor_secret.isnot(None),
                                         User.two_factor_pending_secret.isnot(None))).all():
        for column in ('two_factor_secret', 'two_factor_pending_secret'):
            token = getattr(user, column)
            if not token:
                continue
            try:
                setattr(user, column, fernet.rotate(token.encode()).decode())
                rotated += 1
            except InvalidToken:
                unreadable += 1
    return rotated, unreadable


def _encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(token):
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        current_app.logger.error("2FA secret could not be decrypted (encryption key changed?)")
        return None


# --------------------------------------------------------------------------
# Codes
# --------------------------------------------------------------------------

def _clean_code(code):
    return ''.join(ch for ch in str(code or '') if ch.isdigit())


def _matching_step(secret, code, now=None):
    """The time step a valid code belongs to, or None."""
    code = _clean_code(code)
    if len(code) != 6:
        return None
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    now = now if now is not None else time.time()
    current = int(now // TOTP_INTERVAL)
    for offset in range(-VALID_WINDOW, VALID_WINDOW + 1):
        step = current + offset
        if secrets.compare_digest(totp.at(step * TOTP_INTERVAL), code):
            return step
    return None


def verify_code(user, code, now=None):
    """Check a TOTP code for an enabled user and record its step (one use)."""
    secret = _decrypt(user.two_factor_secret)
    if not user.two_factor_enabled or not secret:
        return False
    step = _matching_step(secret, code, now)
    if step is None or (user.two_factor_last_step is not None and step <= user.two_factor_last_step):
        return False
    user.two_factor_last_step = step
    return True


def _normalize_recovery(code):
    return ''.join(ch for ch in str(code or '').upper() if ch.isalnum())


def _new_recovery_codes():
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = ''.join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f'{raw[:5]}-{raw[5:]}')
    return codes


def _store_recovery_codes(user, codes):
    user.two_factor_recovery_codes = json.dumps(
        [generate_password_hash(_normalize_recovery(c)) for c in codes])


def use_recovery_code(user, code):
    """Accept an unused recovery code once; True when it matched."""
    normalized = _normalize_recovery(code)
    if not user.two_factor_enabled or not normalized:
        return False
    try:
        hashes = json.loads(user.two_factor_recovery_codes or '[]')
    except ValueError:
        hashes = []
    for index, hashed in enumerate(hashes):
        if check_password_hash(hashed, normalized):
            del hashes[index]
            user.two_factor_recovery_codes = json.dumps(hashes)
            return True
    return False


def remaining_recovery_codes(user):
    try:
        return len(json.loads(user.two_factor_recovery_codes or '[]'))
    except ValueError:
        return 0


# --------------------------------------------------------------------------
# Lifecycle
# --------------------------------------------------------------------------

def _qr_data_uri(uri):
    try:
        import qrcode
        image = qrcode.make(uri)
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()
    except Exception:  # pragma: no cover - QR is a convenience; the URI/secret still work
        current_app.logger.warning("QR code generation failed", exc_info=True)
        return None


def begin_setup(user):
    """Create a pending secret; 2FA stays off until ``enable`` confirms a code."""
    if user.two_factor_enabled:
        raise TwoFactorError('Two-factor authentication is already enabled')
    secret = pyotp.random_base32()
    user.two_factor_pending_secret = _encrypt(secret)
    uri = pyotp.TOTP(secret, interval=TOTP_INTERVAL).provisioning_uri(
        name=user.email or user.username,
        issuer_name=current_app.config.get('TWO_FACTOR_ISSUER', 'NGO Accounting'))
    return {'secret': secret, 'otpauth_uri': uri, 'qr_code': _qr_data_uri(uri)}


def enable(user, code, now=None):
    """Switch 2FA on after a code from the pending secret; returns recovery codes."""
    if user.two_factor_enabled:
        raise TwoFactorError('Two-factor authentication is already enabled')
    secret = _decrypt(user.two_factor_pending_secret)
    if not secret:
        raise TwoFactorError('Start the setup first')
    step = _matching_step(secret, code, now)
    if step is None:
        raise TwoFactorError('Invalid code')
    user.two_factor_secret = user.two_factor_pending_secret
    user.two_factor_pending_secret = None
    user.two_factor_enabled = True
    user.two_factor_enabled_at = datetime.utcnow()
    user.two_factor_last_step = step
    codes = _new_recovery_codes()
    _store_recovery_codes(user, codes)
    return codes


def regenerate_recovery_codes(user):
    if not user.two_factor_enabled:
        raise TwoFactorError('Two-factor authentication is not enabled')
    codes = _new_recovery_codes()
    _store_recovery_codes(user, codes)
    return codes


def disable(user):
    user.two_factor_enabled = False
    user.two_factor_secret = None
    user.two_factor_pending_secret = None
    user.two_factor_recovery_codes = None
    user.two_factor_last_step = None
    user.two_factor_enabled_at = None


def verify_second_factor(user, code=None, recovery_code=None, now=None):
    """A TOTP code or a recovery code; which one was used, or None."""
    if code and verify_code(user, code, now):
        return 'totp'
    if recovery_code and use_recovery_code(user, recovery_code):
        return 'recovery_code'
    return None


def setup_required(user):
    """True when the user's role demands 2FA and the user has not turned it on."""
    return bool(user.role and user.role.require_two_factor and not user.two_factor_enabled)


def status(user):
    return {
        'enabled': bool(user.two_factor_enabled),
        'enabled_at': user.two_factor_enabled_at.isoformat() if user.two_factor_enabled_at else None,
        'required_by_role': bool(user.role and user.role.require_two_factor),
        'setup_pending': bool(user.two_factor_pending_secret) and not user.two_factor_enabled,
        'recovery_codes_remaining': remaining_recovery_codes(user) if user.two_factor_enabled else 0,
    }


# --------------------------------------------------------------------------
# Login challenge token
# --------------------------------------------------------------------------

def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt=MFA_TOKEN_SALT)


def issue_mfa_token(user):
    # Bound to the password hash: a password change invalidates pending challenges.
    return _serializer().dumps({'uid': user.id, 'pw': user.password[-12:]})


def read_mfa_token(token):
    """The user id in a valid, unexpired challenge token, else None."""
    from models import User
    try:
        data = _serializer().loads(token or '', max_age=current_app.config.get('MFA_TOKEN_MAX_AGE', 300))
    except (BadSignature, SignatureExpired):
        return None
    user = db.session.get(User, data.get('uid'))
    if not user or not user.is_active or user.password[-12:] != data.get('pw'):
        return None
    return user
