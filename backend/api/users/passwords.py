# backend/api/users/passwords.py
"""Passwords set by an administrator, and unlocking accounts."""
import secrets
from flask import g, jsonify, request
from models import User, db
from services.audit_service import log_audit_trail
from services.session_service import (
    get_account_lockout as account_lockout,
    revoke_user_sessions,
    unlock_account,
)
from services.token_service import revoke_all_user_tokens
from utils.clock import utcnow
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.validators import validate_password
from werkzeug.security import check_password_hash, generate_password_hash
from .blueprint import users_bp
from .guards import _is_user_admin, _target_guard


@users_bp.route('/<int:user_id>/change-password', methods=['POST'])
@check_permission('user_update')
def change_user_password(user_id):
    """Change user password with security validation"""
    user = db.get_or_404(User, user_id)
    current_user = g.current_user
    data = request.get_json()
    
    # Security check: users can only change their own password unless they're admin
    is_admin = _is_user_admin(current_user)
    if user.id != current_user.id and not is_admin:
        return jsonify({'message': 'Insufficient permissions to change this user\'s password'}), 403
    refused = _target_guard(user, "change this user's password")
    if refused:
        return refused
    
    # For self-password change, require current password
    if user.id == current_user.id:
        if not data.get('current_password'):
            return jsonify({'message': 'Current password is required'}), 400
        
        if not check_password_hash(user.password, data['current_password']):
            log_audit_trail('users', user.id, 'PASSWORD_CHANGE_FAILED', 
                           new_values={'reason': 'incorrect_current_password'})
            return jsonify({'message': 'Current password is incorrect'}), 400
    
    # Validate new password
    if not data.get('new_password'):
        return jsonify({'message': 'New password is required'}), 400
    
    if not validate_password(data['new_password']):
        return jsonify({
            'message': 'New password does not meet security requirements',
            'requirements': [
                'At least 8 characters long',
                'Contains uppercase and lowercase letters',
                'Contains at least one number',
                'Contains at least one special character'
            ]
        }), 400
    
    # Check if new password is different from current
    if check_password_hash(user.password, data['new_password']):
        return jsonify({'message': 'New password must be different from current password'}), 400
    
    try:
        # Update password. Set by someone else, it is temporary.
        user.password = generate_password_hash(data['new_password'])
        user.must_change_password = user.id != current_user.id
        user.password_changed_at = utcnow()
        revoke_user_sessions(user.id)
        revoke_all_user_tokens(user.id, commit=False)
        db.session.commit()
        
        log_audit_trail('users', user.id, 'PASSWORD_CHANGED', 
                       new_values={'changed_by': current_user.username})
        
        # Send password change notification email (if email service configured)
        # This would be implemented in a production system
        
        return jsonify({'message': 'Password changed successfully'})
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to change password',
            'request_id': internal_error_reference(e)
        }), 500

@users_bp.route('/<int:user_id>/reset-password', methods=['POST'])
@check_permission('user_admin')  # Admin only
def reset_user_password(user_id):
    """Reset user password (admin function)"""
    user = db.get_or_404(User, user_id)
    current_user = g.current_user
    refused = _target_guard(user, "reset this user's password")
    if refused:
        return refused
    
    # Generate temporary password
    temp_password = secrets.token_urlsafe(12)
    
    try:
        # Update password; the user must replace it at the next login
        user.password = generate_password_hash(temp_password)
        user.must_change_password = True
        user.password_changed_at = utcnow()
        revoke_user_sessions(user.id)
        revoke_all_user_tokens(user.id, commit=False)
        db.session.commit()
        
        log_audit_trail('users', user.id, 'PASSWORD_RESET', 
                       new_values={'reset_by': current_user.username})
        
        return jsonify({
            'message': 'Password reset successfully',
            'temporary_password': temp_password,
            'instructions': 'User must change this password on next login'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to reset password',
            'request_id': internal_error_reference(e)
        }), 500

@users_bp.route('/<int:user_id>/unlock', methods=['POST'])
@check_permission('user_admin')
def unlock_user(user_id):
    """Clear the failed logins that locked an account (Phase 7)."""
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({'message': 'User not found'}), 404
    refused = _target_guard(user, 'unlock this user')
    if refused:
        return refused
    was_locked = account_lockout(user.username) is not None
    cleared = unlock_account(user.username)
    log_audit_trail('users', user.id, 'ACCOUNT_UNLOCKED',
                    new_values={'was_locked': was_locked, 'failed_attempts_cleared': cleared,
                                'unlocked_by': g.current_user.username}, commit=False)
    db.session.commit()
    return jsonify({'message': 'Account unlocked', 'user_id': user.id, 'was_locked': was_locked})
