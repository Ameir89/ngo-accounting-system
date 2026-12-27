# backend/api/users/guards.py
"""Privilege checks shared by the user and role endpoints (Phase 7, security guide 4.5):
no one grants, or acts on an account holding, permissions they do not hold."""
import json
from flask import g, jsonify
from services.session_service import get_account_lockout as account_lockout
from utils.permissions import missing_for, unknown_permissions, user_permission_set


def _is_user_admin(user):
    """Full administrators ('*') and roles granted user_admin may manage other
    users' roles, status and passwords."""
    permissions = json.loads(user.role.permissions or '[]') if user and user.role else []
    return '*' in permissions or 'user_admin' in permissions


def _beyond_actor(permissions, action):
    """403 when `permissions` include any the current user does not hold.

    Stops a user_admin who is not a full administrator from creating or
    editing stronger roles and accounts (privilege escalation)."""
    missing = missing_for(user_permission_set(g.current_user), permissions)
    if not missing:
        return None
    return jsonify({
        'message': f'You cannot {action}: it carries permissions you do not hold',
        'code': 'privilege_escalation',
        'missing_permissions': missing[:20],
    }), 403


def _target_guard(user, action):
    """Refuse to act on another account that holds more than the actor."""
    if user.id == g.current_user.id:
        return None
    return _beyond_actor(user_permission_set(user), action)


def _validated_permission_list(permissions):
    """(list, error response). Only real permission names (or '*') are accepted."""
    if not isinstance(permissions, list):
        return None, (jsonify({'message': 'Permissions must be a list'}), 400)
    unknown = unknown_permissions(permissions)
    if unknown:
        return None, (jsonify({'message': 'Unknown permissions', 'unknown_permissions': unknown[:20]}), 400)
    return sorted(set(permissions)), None


def _account_lock_iso(user):
    locked = account_lockout(user.username)
    return locked.isoformat() if locked else None
