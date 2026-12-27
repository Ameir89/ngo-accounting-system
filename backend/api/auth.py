# backend/api/auth.py - Enhanced Authentication API with Security
from flask import Blueprint, request, jsonify, g, current_app
from flask_jwt_extended import (
    create_access_token, create_refresh_token, jwt_required,
    get_jwt_identity, get_jwt, verify_jwt_in_request,
    set_access_cookies, set_refresh_cookies, unset_jwt_cookies
)
from werkzeug.security import check_password_hash, generate_password_hash
from datetime import datetime, timedelta
import secrets
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import smtplib
import json
import ipaddress
import time

from models import db, User, Role, AuditLog
from utils.validators import validate_email, validate_password
from utils.request_validator import RequestValidator
from services.audit_service import log_audit_trail
from utils.rate_limit import limiter
from services.token_service import revoke_token, revoke_all_user_tokens
from services import two_factor_service as two_factor
from utils.schemas import (use_schema, TwoFactorLoginSchema, TwoFactorCodeSchema,
                           TwoFactorConfirmSchema)

auth_bp = Blueprint('auth', __name__)
validator = RequestValidator()

# Sessions, lockouts and reset tokens live in the database (services/session_service.py)
# so every Gunicorn worker sees the same state and it survives restarts.
from services import session_service as sessions

PASSWORD_RESET_EXPIRY = int(sessions.PASSWORD_RESET_EXPIRY.total_seconds() // 60)  # minutes
LOCKOUT_DURATION = int(sessions.LOCKOUT_DURATION.total_seconds() // 60)  # minutes


def record_failed_attempt(ip_address, username=None):
    sessions.record_failed_login(ip_address, username)
    if sessions.get_lockout(ip_address):
        current_app.logger.warning("IP %s locked after repeated failed logins", ip_address)
    if username and sessions.get_account_lockout(username):
        current_app.logger.warning("Account locked after repeated failed logins (from IP %s)", ip_address)


def _locked_response(ip_address, username):
    """429 when the IP or the account is locked, else None. The account
    message is the same for unknown usernames."""
    lock_time = sessions.get_lockout(ip_address)
    if lock_time:
        return jsonify({
            'message': 'IP temporarily blocked due to multiple failed attempts',
            'code': 'ip_locked',
            'locked_until': lock_time.isoformat(),
            'retry_after_minutes': LOCKOUT_DURATION
        }), 429
    account_lock = sessions.get_account_lockout(username)
    if account_lock:
        minutes = max(1, int((account_lock - datetime.utcnow()).total_seconds() // 60) + 1)
        return jsonify({
            'message': 'Account temporarily locked due to multiple failed attempts',
            'code': 'account_locked',
            'locked_until': account_lock.isoformat(),
            'retry_after_minutes': minutes
        }), 429
    return None

def get_client_info(request):
    """Extract client information from request"""
    # remote_addr is the real client IP: behind a proxy, ProxyFix (TRUSTED_PROXY_COUNT)
    # rewrites it from X-Forwarded-For. Reading the header directly would let any
    # client spoof its IP and bypass the login lockout.
    client_ip = request.remote_addr
    
    user_agent = request.headers.get('User-Agent', '')[:200]  # Truncate long user agents
    
    return {
        'ip_address': client_ip,
        'user_agent': user_agent,
        'timestamp': datetime.utcnow()
    }

def _issue_login(user, client_info, method='password'):
    """Open a session for an authenticated user and return the login response.

    The tokens go into httpOnly cookies (plus readable CSRF cookies); they are
    added to the JSON body only when AUTH_TOKENS_IN_BODY is on.
    """
    sessions.clear_failed_logins(client_info['ip_address'], user.username)
    session = sessions.create_session(user.id, client_info['ip_address'], client_info['user_agent'])
    session_id = session.id
    user.last_login = datetime.utcnow()
    db.session.commit()

    additional_claims = {
        'user_id': user.id,
        'role': user.role.name,
        'session_id': session_id,
        'ip_address': client_info['ip_address'],
        'user_agent_hash': abs(hash(client_info['user_agent'])) % 1000000,
        'amr': method,
    }
    access_token = create_access_token(identity=str(user.id), additional_claims=additional_claims)
    refresh_token = create_refresh_token(identity=str(user.id),
                                         additional_claims={'session_id': session_id, 'amr': method})

    log_audit_trail('users', user.id, 'LOGIN_SUCCESS',
                    new_values={'session_id': session_id, 'method': method, **client_info},
                    user_id=user.id)

    try:
        user_permissions = json.loads(user.role.permissions or '[]')
    except (TypeError, ValueError):
        user_permissions = []

    access_seconds = int(current_app.config['JWT_ACCESS_TOKEN_EXPIRES'].total_seconds())
    body = {
        'success': True,
        'token_type': 'Bearer',
        'expires_in': access_seconds,
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'full_name': f"{user.first_name} {user.last_name}",
            'role': {
                'id': user.role.id,
                'name': user.role.name,
                'description': user.role.description
            },
            'language': user.language,
            'permissions': user_permissions,
            'org_unit_id': user.org_unit_id,
            'data_scope': user.data_scope or 'all',
            'last_login': user.last_login.isoformat(),
            'two_factor_enabled': bool(user.two_factor_enabled),
            'two_factor_setup_required': two_factor.setup_required(user),
            'password_change_required': bool(user.must_change_password),
        },
        'session_info': {
            'session_id': session_id,
            'expires_at': (datetime.utcnow() + timedelta(seconds=access_seconds)).isoformat(),
            'created_at': datetime.utcnow().isoformat()
        }
    }
    if current_app.config.get('AUTH_TOKENS_IN_BODY'):
        body['access_token'] = access_token
        body['refresh_token'] = refresh_token
    response = jsonify(body)
    set_access_cookies(response, access_token)
    set_refresh_cookies(response, refresh_token)
    return response


@auth_bp.route('/login', methods=['POST'])
@limiter.limit(lambda: current_app.config.get('LOGIN_RATE_LIMIT', '10 per minute'))
@validator.validate_request('login')
def login():
    """Password step of the login. With 2FA on, returns a challenge instead of tokens."""
    data = request.validated_data
    client_info = get_client_info(request)
    
    # IP or account locked: the password is not even checked
    locked = _locked_response(client_info['ip_address'], data['username'])
    if locked:
        return locked
    
    # Find and validate user
    user = User.query.filter_by(username=data['username']).first()
    
    if not user or not user.is_active:
        record_failed_attempt(client_info['ip_address'], data['username'])
        log_audit_trail('users', user.id if user else 0, 'LOGIN_FAILED', 
                       new_values={
                           'username': data['username'], 
                           'reason': 'user_not_found_or_inactive',
                           **client_info
                       }, user_id=(user.id if user else None))
        return jsonify({'message': 'Invalid credentials'}), 401
    
    # Verify password
    if not check_password_hash(user.password, data['password']):
        record_failed_attempt(client_info['ip_address'], data['username'])
        log_audit_trail('users', user.id, 'LOGIN_FAILED', 
                       new_values={
                           'username': data['username'], 
                           'reason': 'incorrect_password',
                           **client_info
                       }, user_id=user.id)
        return jsonify({'message': 'Invalid credentials'}), 401
    
    # Second factor: hand out a short-lived challenge token, never a user id
    if user.two_factor_enabled:
        return jsonify({
            'message': '2FA code required',
            'requires_2fa': True,
            'mfa_token': two_factor.issue_mfa_token(user),
            'expires_in': current_app.config.get('MFA_TOKEN_MAX_AGE', 300),
        }), 200

    return _issue_login(user, client_info)


@auth_bp.route('/login/2fa', methods=['POST'])
@limiter.limit(lambda: current_app.config.get('LOGIN_RATE_LIMIT', '10 per minute'))
@use_schema(TwoFactorLoginSchema)
def login_two_factor():
    """Code step of the login: {mfa_token, code} or {mfa_token, recovery_code}."""
    data = request.validated_data
    client_info = get_client_info(request)

    user = two_factor.read_mfa_token(data.get('mfa_token'))
    if user is None:
        return jsonify({'message': 'The login challenge has expired. Sign in again.',
                        'code': 'mfa_token_invalid'}), 401
    locked = _locked_response(client_info['ip_address'], user.username)
    if locked:
        return locked

    method = two_factor.verify_second_factor(user, code=data.get('code'),
                                             recovery_code=data.get('recovery_code'))
    if method is None:
        db.session.rollback()
        record_failed_attempt(client_info['ip_address'], user.username)
        log_audit_trail('users', user.id, 'LOGIN_2FA_FAILED',
                        new_values={'username': user.username, **client_info}, user_id=user.id)
        return jsonify({'message': 'Invalid 2FA code'}), 401

    if method == 'recovery_code':
        log_audit_trail('users', user.id, '2FA_RECOVERY_USED',
                        new_values={'remaining': two_factor.remaining_recovery_codes(user), **client_info},
                        user_id=user.id)
    return _issue_login(user, client_info, method='password+' + method)


@auth_bp.route('/refresh', methods=['POST'])
@jwt_required(refresh=True)
def refresh_token():
    """New access token from the refresh cookie (with X-CSRF-TOKEN) or a Bearer refresh token."""
    current_user_id = get_jwt_identity()
    jwt_claims = get_jwt()
    session_id = jwt_claims.get('session_id')
    
    # Validate user exists and is active
    user = db.session.get(User, int(current_user_id))
    if not user or not user.is_active:
        return jsonify({'message': 'User not found or inactive'}), 401

    # Validate session is still active
    session = sessions.get_active_session(session_id, user.id)
    if session is None:
        return jsonify({'message': 'Session expired or invalid'}), 401
    sessions.touch_session(session)

    client_info = get_client_info(request)
    
    # Create new access token
    additional_claims = {
        'user_id': user.id,
        'role': user.role.name,
        'session_id': session_id,
        'ip_address': client_info['ip_address'],
        'user_agent_hash': abs(hash(client_info['user_agent'])) % 1000000,
        'amr': jwt_claims.get('amr', 'password'),
    }
    
    new_access_token = create_access_token(identity=str(user.id), additional_claims=additional_claims)
    
    log_audit_trail('users', user.id, 'TOKEN_REFRESHED', 
                   new_values={'session_id': session_id, **client_info}, user_id=user.id)
    
    body = {
        'token_type': 'Bearer',
        'expires_in': int(current_app.config['JWT_ACCESS_TOKEN_EXPIRES'].total_seconds()),
        'refreshed_at': datetime.utcnow().isoformat()
    }
    if current_app.config.get('AUTH_TOKENS_IN_BODY'):
        body['access_token'] = new_access_token
    response = jsonify(body)
    set_access_cookies(response, new_access_token)
    return response

@auth_bp.route('/logout', methods=['POST'])
def logout():
    """Close the session and clear the auth cookies.

    The cookies are httpOnly, so only the server can remove them: they are
    cleared even when the access token is missing or expired.
    """
    jwt_claims = None
    try:
        verify_jwt_in_request()
        jwt_claims = get_jwt()
    except Exception:
        jwt_claims = None

    body = {'message': 'Logged out successfully', 'logged_out_at': datetime.utcnow().isoformat()}
    if jwt_claims:
        current_user_id = get_jwt_identity()
        session_id = jwt_claims.get('session_id')
        # Closing the session also invalidates its refresh token; the access token
        # is blocklisted as well (it may predate session tracking).
        sessions.revoke_session(session_id)
        revoke_token(jwt_claims)
        client_info = get_client_info(request)
        log_audit_trail('users', current_user_id, 'LOGOUT',
                        new_values={'session_id': session_id, **client_info}, user_id=current_user_id)

    response = jsonify(body)
    unset_jwt_cookies(response)
    return response

@auth_bp.route('/logout-all', methods=['POST'])
@jwt_required()
def logout_all_sessions():
    """Logout from all active sessions"""
    current_user_id = get_jwt_identity()
    
    session_count = sessions.revoke_user_sessions(current_user_id)
    revoke_all_user_tokens(current_user_id)
    
    client_info = get_client_info(request)
    
    log_audit_trail('users', current_user_id, 'LOGOUT_ALL_SESSIONS', 
                   new_values={'sessions_terminated': session_count, **client_info}, user_id=current_user_id)
    
    return jsonify({
        'message': 'All sessions logged out successfully',
        'sessions_terminated': session_count,
        'logged_out_at': datetime.utcnow().isoformat()
    })

@auth_bp.route('/change-password', methods=['POST', 'PUT'])
@limiter.limit('10 per hour')
@jwt_required()
def change_password():
    """Enhanced password change with security validation"""
    current_user_id = get_jwt_identity()
    user = User.query.get(current_user_id)
    
    if not user:
        return jsonify({'message': 'User not found'}), 404
    
    data = request.get_json()
    
    # Validate required fields
    if not data.get('current_password') or not data.get('new_password'):
        return jsonify({'message': 'Current password and new password are required'}), 400
    
    # Verify current password
    if not check_password_hash(user.password, data['current_password']):
        client_info = get_client_info(request)
        log_audit_trail('users', user.id, 'PASSWORD_CHANGE_FAILED', 
                       new_values={'reason': 'incorrect_current_password', **client_info}, user_id=user.id)
        return jsonify({'message': 'Current password is incorrect'}), 400
    
    # Validate new password strength
    if not validate_password(data['new_password']):
        return jsonify({
            'message': 'New password does not meet security requirements',
            'requirements': [
                'At least 8 characters long',
                'Contains uppercase and lowercase letters',
                'Contains at least one number',
                'Contains at least one special character (!@#$%^&*(),.?":{}|<>)'
            ]
        }), 400
    
    # Check if new password is different from current
    if check_password_hash(user.password, data['new_password']):
        return jsonify({'message': 'New password must be different from current password'}), 400
    
    # Update password. Every session and token (including this one) becomes
    # invalid: the user logs in again with the new password.
    user.password = generate_password_hash(data['new_password'])
    user.must_change_password = False
    user.password_changed_at = datetime.utcnow()
    sessions_terminated = sessions.revoke_user_sessions(user.id)
    revoke_all_user_tokens(user.id, commit=False)
    db.session.commit()

    client_info = get_client_info(request)
    log_audit_trail('users', user.id, 'PASSWORD_CHANGED', 
                   new_values={**client_info}, user_id=user.id)
    
    # Send email notification (if configured)
    send_password_change_notification(user.email, user.first_name)
    
    return jsonify({
        'message': 'Password changed successfully',
        'sessions_terminated': sessions_terminated,
        'changed_at': datetime.utcnow().isoformat()
    })

@auth_bp.route('/forgot-password', methods=['POST'])
@limiter.limit('5 per hour')
def forgot_password():
    """Request password reset with rate limiting"""
    data = request.get_json()
    
    if not data.get('email'):
        return jsonify({'message': 'Email is required'}), 400
    
    client_info = get_client_info(request)
    
    # Rate limiting check (max 3 reset requests per hour per IP)
    if sessions.reset_requests_exceeded(client_info['ip_address']):
        return jsonify({
            'message': 'Too many password reset attempts. Please try again later.',
            'retry_after_minutes': 60
        }), 429

    sessions.record_reset_request(client_info['ip_address'])
    db.session.commit()

    user = User.query.filter_by(email=data['email']).first()

    # Always return success to prevent email enumeration
    if user and user.is_active:
        reset_token = sessions.create_reset_token(user.id, client_info['ip_address'])
        db.session.commit()

        # Send reset email
        if send_password_reset_email(user.email, user.first_name, reset_token):
            email_sent = True
        else:
            email_sent = False
        
        log_audit_trail('users', user.id, 'PASSWORD_RESET_REQUESTED', 
                       new_values={'email_sent': email_sent, **client_info}, user_id=user.id)
    
    return jsonify({
        'message': 'If the email exists in our system, a password reset link has been sent',
        'instructions': 'Check your email for reset instructions. The link will expire in 60 minutes.'
    })

@auth_bp.route('/reset-password', methods=['POST'])
@limiter.limit('10 per hour')
def reset_password():
    """Reset password using token with enhanced validation"""
    data = request.get_json()
    
    required_fields = ['token', 'new_password']
    for field in required_fields:
        if not data.get(field):
            return jsonify({'message': f'{field} is required'}), 400
    
    token = data['token']
    client_info = get_client_info(request)
    
    # Verify token exists, is unused and not expired
    token_row, token_error = sessions.find_reset_token(token)
    if token_error == 'invalid':
        log_audit_trail('users', 0, 'PASSWORD_RESET_FAILED',
                       new_values={'reason': 'invalid_token', **client_info}, user_id=None)
        return jsonify({'message': 'Invalid or expired reset token'}), 400
    if token_error == 'expired':
        log_audit_trail('users', token_row.user_id, 'PASSWORD_RESET_FAILED',
                       new_values={'reason': 'token_expired', **client_info}, user_id=token_row.user_id)
        return jsonify({'message': 'Reset token has expired'}), 400
    
    # Validate new password
    if not validate_password(data['new_password']):
        return jsonify({
            'message': 'Password does not meet security requirements',
            'requirements': [
                'At least 8 characters long',
                'Contains uppercase and lowercase letters',
                'Contains at least one number',
                'Contains at least one special character'
            ]
        }), 400
    
    # Update password
    user = db.session.get(User, token_row.user_id)
    if not user or not user.is_active:
        token_row.used_at = datetime.utcnow()
        db.session.commit()
        return jsonify({'message': 'User not found or inactive'}), 400
    
    # Check if new password is different from current
    if check_password_hash(user.password, data['new_password']):
        return jsonify({'message': 'New password must be different from current password'}), 400
    
    # Update password, consume the token and end every session (one transaction)
    user.password = generate_password_hash(data['new_password'])
    user.must_change_password = False
    user.password_changed_at = datetime.utcnow()
    token_row.used_at = datetime.utcnow()
    sessions.revoke_user_sessions(user.id)
    revoke_all_user_tokens(user.id, commit=False)
    db.session.commit()

    log_audit_trail('users', user.id, 'PASSWORD_RESET_COMPLETED', 
                   new_values={**client_info}, user_id=user.id)
    
    # Send confirmation email
    send_password_reset_confirmation(user.email, user.first_name)
    
    return jsonify({
        'message': 'Password reset successfully',
        'instructions': 'Please log in with your new password. All existing sessions have been terminated.',
        'reset_at': datetime.utcnow().isoformat()
    })

@auth_bp.route('/me', methods=['GET'])
@jwt_required()
def get_current_user():
    """Get current user information with session details"""
    current_user_id = get_jwt_identity()
    jwt_claims = get_jwt()
    session_id = jwt_claims.get('session_id')
    
    user = db.session.get(User, int(current_user_id))
    
    if not user or not user.is_active:
        return jsonify({'message': 'User not found or inactive'}), 401
    
    try:
        user_permissions = json.loads(user.role.permissions or '[]')
    except:
        user_permissions = []
    
    # Get active sessions count
    active_session_count = sessions.active_sessions_query(user.id).count()
    
    return jsonify({
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'full_name': f"{user.first_name} {user.last_name}",
            'phone': user.phone,
            'language': user.language,
            'role': {
                'id': user.role.id,
                'name': user.role.name,
                'description': user.role.description,
                'permissions': user_permissions
            },
            'account_info': {
                'is_active': user.is_active,
                'created_at': user.created_at.isoformat(),
                'last_login': user.last_login.isoformat() if user.last_login else None,
                'two_factor_enabled': bool(user.two_factor_enabled)
            },
            'two_factor_enabled': bool(user.two_factor_enabled),
            'two_factor_setup_required': two_factor.setup_required(user),
            'password_change_required': bool(user.must_change_password),
            'permissions': user_permissions,
            'org_unit_id': user.org_unit_id,
            'data_scope': user.data_scope or 'all'
        },
        'session_info': {
            'current_session_id': session_id,
            'active_sessions': active_session_count,
            'token_issued_at': jwt_claims.get('iat'),
            'token_expires_at': jwt_claims.get('exp')
        }
    })

@auth_bp.route('/sessions', methods=['GET'])
@jwt_required()
def get_active_sessions():
    """Get information about active sessions"""
    current_user_id = get_jwt_identity()
    jwt_claims = get_jwt()
    current_session_id = jwt_claims.get('session_id')
    
    user_sessions = sessions.active_sessions_query(current_user_id).order_by(
        sessions.UserSession.created_at.desc()).all()
    sessions_info = [{
        'session_id': session.id,
        'is_current': session.id == current_session_id,
        'created_at': session.created_at.isoformat(),
        'last_activity': session.last_activity.isoformat(),
        'user_agent': session.user_agent or 'Unknown',
        'ip_address': session.ip_address or 'Unknown',
    } for session in user_sessions]
    
    return jsonify({
        'active_sessions': sessions_info,
        'total_sessions': len(sessions_info),
        'current_session_id': current_session_id
    })

@auth_bp.route('/sessions/<session_id>', methods=['DELETE'])
@jwt_required()
def terminate_session(session_id):
    """Terminate a specific session"""
    current_user_id = get_jwt_identity()
    jwt_claims = get_jwt()
    current_session_id = jwt_claims.get('session_id')
    
    if session_id == current_session_id:
        return jsonify({'message': 'Cannot terminate current session. Use logout instead.'}), 400
    
    # Remove session
    session = sessions.get_active_session(session_id, current_user_id)
    if session is not None:
        sessions.revoke_session(session.id, commit=True)

        client_info = get_client_info(request)
        log_audit_trail('users', current_user_id, 'SESSION_TERMINATED', 
                       new_values={'terminated_session_id': session_id, **client_info}, user_id=current_user_id)
        
        return jsonify({
            'message': 'Session terminated successfully',
            'terminated_session_id': session_id
        })
    else:
        return jsonify({'message': 'Session not found'}), 404

# Helper functions
def send_password_change_notification(email, first_name):
    """Send password change notification email"""
    try:
        smtp_config = {
            'server': current_app.config.get('MAIL_SERVER'),
            'port': current_app.config.get('MAIL_PORT', 587),
            'username': current_app.config.get('MAIL_USERNAME'),
            'password': current_app.config.get('MAIL_PASSWORD')
        }
        
        if not all(smtp_config.values()):
            current_app.logger.warning("Email configuration incomplete")
            return False
        
        msg = MIMEMultipart()
        msg['From'] = smtp_config['username']
        msg['To'] = email
        msg['Subject'] = f'{current_app.config.get("ORG_NAME", "NGO Accounting")} - Password Changed'
        
        body = f"""
        Dear {first_name},
        
        Your password has been successfully changed for your {current_app.config.get('ORG_NAME', 'NGO Accounting')} account.
        
        If you did not make this change, please contact your administrator immediately.
        
        Security Details:
        - Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC
        - All other sessions have been terminated for security
        
        Best regards,
        {current_app.config.get('ORG_NAME', 'NGO Accounting')} Security Team
        """
        
        msg.attach(MIMEText(body, 'plain'))
        
        server = smtplib.SMTP(smtp_config['server'], smtp_config['port'])
        server.starttls()
        server.login(smtp_config['username'], smtp_config['password'])
        server.sendmail(smtp_config['username'], email, msg.as_string())
        server.quit()
        
        return True
    except Exception as e:
        current_app.logger.error(f"Failed to send password change notification: {e}")
        return False

def send_password_reset_email(email, first_name, reset_token):
    """Send password reset email"""
    try:
        smtp_config = {
            'server': current_app.config.get('MAIL_SERVER'),
            'port': current_app.config.get('MAIL_PORT', 587),
            'username': current_app.config.get('MAIL_USERNAME'),
            'password': current_app.config.get('MAIL_PASSWORD')
        }
        
        if not all(smtp_config.values()):
            return False
        
        reset_url = f"{current_app.config.get('FRONTEND_URL', 'http://localhost:3000')}/reset-password?token={reset_token}"
        
        msg = MIMEMultipart()
        msg['From'] = smtp_config['username']
        msg['To'] = email
        msg['Subject'] = f'{current_app.config.get("ORG_NAME", "NGO Accounting")} - Password Reset'
        
        body = f"""
        Dear {first_name},
        
        You have requested a password reset for your {current_app.config.get('ORG_NAME', 'NGO Accounting')} account.
        
        Click the link below to reset your password:
        {reset_url}
        
        This link will expire in {PASSWORD_RESET_EXPIRY} minutes for security reasons.
        
        If you did not request this reset, please ignore this email and contact your administrator if you have concerns.
        
        Best regards,
        {current_app.config.get('ORG_NAME', 'NGO Accounting')} Team
        """
        
        msg.attach(MIMEText(body, 'plain'))
        
        server = smtplib.SMTP(smtp_config['server'], smtp_config['port'])
        server.starttls()
        server.login(smtp_config['username'], smtp_config['password'])
        server.sendmail(smtp_config['username'], email, msg.as_string())
        server.quit()
        
        return True
    except Exception as e:
        current_app.logger.error(f"Failed to send password reset email: {e}")
        return False

def send_password_reset_confirmation(email, first_name):
    """Send password reset confirmation email"""
    try:
        smtp_config = {
            'server': current_app.config.get('MAIL_SERVER'),
            'port': current_app.config.get('MAIL_PORT', 587),
            'username': current_app.config.get('MAIL_USERNAME'),
            'password': current_app.config.get('MAIL_PASSWORD')
        }
        
        if not all(smtp_config.values()):
            return False

        msg = MIMEMultipart()
        msg['From'] = smtp_config['username']
        msg['To'] = email
        msg['Subject'] = f'{current_app.config.get("ORG_NAME", "NGO Accounting")} - Password Reset Completed'
        
        body = f"""
        Dear {first_name},
        
        Your password has been successfully reset for your {current_app.config.get('ORG_NAME', 'NGO Accounting')} account.
        
        Security Details:
        - Reset completed: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC
        - All existing sessions have been terminated
        
        You can now log in with your new password.
        
        If you did not perform this reset, please contact your administrator immediately.
        
        Best regards,
        {current_app.config.get('ORG_NAME', 'NGO Accounting')} Security Team
        """
        
        msg.attach(MIMEText(body, 'plain'))
        
        server = smtplib.SMTP(smtp_config['server'], smtp_config['port'])
        server.starttls()
        server.login(smtp_config['username'], smtp_config['password'])
        server.sendmail(smtp_config['username'], email, msg.as_string())
        server.quit()
        
        return True
    except Exception as e:
        current_app.logger.error(f"Failed to send password reset confirmation: {e}")
        return False

# ---------------------------------------------------------------------------
# Two-factor authentication management (the signed-in user's own account)
# ---------------------------------------------------------------------------

def _current_user_or_401():
    try:
        user = db.session.get(User, int(get_jwt_identity()))
    except (TypeError, ValueError):
        user = None
    if not user or not user.is_active:
        return None
    return user


def _confirm_identity(user, data):
    """Sensitive 2FA changes need the password and, when 2FA is on, a current code."""
    if not check_password_hash(user.password, data.get('password') or ''):
        return 'Password is incorrect'
    if user.two_factor_enabled and not two_factor.verify_second_factor(
            user, code=data.get('code'), recovery_code=data.get('recovery_code')):
        return 'Invalid 2FA code'
    return None


@auth_bp.route('/2fa', methods=['GET'])
@jwt_required()
def two_factor_status():
    user = _current_user_or_401()
    if user is None:
        return jsonify({'message': 'User not found or inactive'}), 401
    return jsonify(two_factor.status(user))


@auth_bp.route('/2fa/setup', methods=['POST'])
@limiter.limit('10 per hour')
@jwt_required()
def two_factor_setup():
    """Start setup: a new secret, its otpauth:// URI and a QR code to scan."""
    user = _current_user_or_401()
    if user is None:
        return jsonify({'message': 'User not found or inactive'}), 401
    try:
        setup = two_factor.begin_setup(user)
    except two_factor.TwoFactorError as exc:
        return jsonify({'message': str(exc)}), 400
    db.session.commit()
    return jsonify(setup)


@auth_bp.route('/2fa/enable', methods=['POST'])
@limiter.limit('10 per hour')
@jwt_required()
@use_schema(TwoFactorCodeSchema)
def two_factor_enable():
    """Confirm a code from the app; 2FA turns on and recovery codes are shown once."""
    user = _current_user_or_401()
    if user is None:
        return jsonify({'message': 'User not found or inactive'}), 401
    data = request.validated_data
    try:
        codes = two_factor.enable(user, data.get('code'))
    except two_factor.TwoFactorError as exc:
        return jsonify({'message': str(exc)}), 400
    log_audit_trail('users', user.id, 'TWO_FACTOR_ENABLED',
                    new_values=get_client_info(request), user_id=user.id)
    db.session.commit()
    return jsonify({'message': 'Two-factor authentication enabled', 'recovery_codes': codes,
                    **two_factor.status(user)})


@auth_bp.route('/2fa/disable', methods=['POST'])
@limiter.limit('10 per hour')
@jwt_required()
@use_schema(TwoFactorConfirmSchema)
def two_factor_disable():
    user = _current_user_or_401()
    if user is None:
        return jsonify({'message': 'User not found or inactive'}), 401
    if not user.two_factor_enabled:
        return jsonify({'message': 'Two-factor authentication is not enabled'}), 400
    if user.role and user.role.require_two_factor:
        return jsonify({'message': 'Your role requires two-factor authentication'}), 403
    error = _confirm_identity(user, request.validated_data)
    if error:
        db.session.rollback()
        return jsonify({'message': error}), 400
    two_factor.disable(user)
    log_audit_trail('users', user.id, 'TWO_FACTOR_DISABLED',
                    new_values=get_client_info(request), user_id=user.id)
    db.session.commit()
    return jsonify({'message': 'Two-factor authentication disabled', **two_factor.status(user)})


@auth_bp.route('/2fa/recovery-codes', methods=['POST'])
@limiter.limit('10 per hour')
@jwt_required()
@use_schema(TwoFactorConfirmSchema)
def two_factor_new_recovery_codes():
    """Replace the recovery codes (the old ones stop working)."""
    user = _current_user_or_401()
    if user is None:
        return jsonify({'message': 'User not found or inactive'}), 401
    if not user.two_factor_enabled:
        return jsonify({'message': 'Two-factor authentication is not enabled'}), 400
    error = _confirm_identity(user, request.validated_data)
    if error:
        db.session.rollback()
        return jsonify({'message': error}), 400
    codes = two_factor.regenerate_recovery_codes(user)
    log_audit_trail('users', user.id, '2FA_CODES_RENEWED',
                    new_values=get_client_info(request), user_id=user.id)
    db.session.commit()
    return jsonify({'recovery_codes': codes, **two_factor.status(user)})
