# Custom decorators
# backend/utils/decorators.py
from functools import wraps
from flask import g, jsonify, request, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from models import db, User
import json


def check_permission(permission):
    """Decorator to check user permissions.

    Never log or echo the Authorization header, the token, or the user's
    permissions: they are credentials / sensitive data.
    """
    def decorator(f):
        @wraps(f)
        @jwt_required()
        def decorated_function(*args, **kwargs):
            current_user_id = get_jwt_identity()
            if not current_user_id:
                return jsonify({'message': 'Invalid token identity'}), 401

            try:
                user = db.session.get(User, int(current_user_id))
            except (TypeError, ValueError):
                return jsonify({'message': 'Invalid token identity'}), 401

            if not user or not user.is_active:
                return jsonify({'message': 'User not found or inactive'}), 401

            try:
                user_permissions = json.loads(user.role.permissions or '[]')
            except (TypeError, ValueError):
                current_app.logger.error("Invalid permissions JSON for role id=%s", user.role_id)
                return jsonify({'message': 'Permission configuration error'}), 500

            # A password handed out by an administrator must be replaced first
            # (POST /auth/change-password only needs a login).
            if getattr(user, 'must_change_password', False):
                return jsonify({
                    'message': 'Change the temporary password to continue.',
                    'code': 'password_change_required'
                }), 403

            # A role that requires 2FA gets no permissions until the user turns it on
            # (the /auth/2fa endpoints only need a login, so setup stays possible).
            if user.role and user.role.require_two_factor and not user.two_factor_enabled:
                return jsonify({
                    'message': 'Your role requires two-factor authentication. Set it up to continue.',
                    'code': 'two_factor_setup_required'
                }), 403

            if permission not in user_permissions and '*' not in user_permissions:
                current_app.logger.info(
                    "Permission '%s' denied for user id=%s on %s %s",
                    permission, user.id, request.method, request.path
                )
                return jsonify({'message': 'Insufficient permissions'}), 403

            g.current_user = user
            return f(*args, **kwargs)

        return decorated_function
    return decorator

# def check_permission(permission):
#     """Decorator to check user permissions"""
#     def decorator(f):
#         @wraps(f)
#         @jwt_required()
#         def decorated_function(*args, **kwargs):
#             current_user_id = get_jwt_identity()
#             print("Current user ID:", current_user_id)  # Debugging line
#             user = User.query.get(current_user_id)
#             if not user or not user.is_active:
#                 print("User not found or inactive")
#                 return jsonify({'message': 'User not found or inactive'}), 401
            
#             try:
#                 user_permissions = json.loads(user.role.permissions or '[]')
#                 if permission not in user_permissions and '*' not in user_permissions:
#                     return jsonify({'message': 'Insufficient permissions'}), 403
#             except:
#                 print("Permission error")
#                 return jsonify({'message': 'Permission error'}), 403
            
#             g.current_user = user
#             return f(*args, **kwargs)
#         return decorated_function
#     return decorator

def rate_limit(requests_per_hour=1000):
    """Simple rate limiting decorator"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            # Simple implementation - in production use Redis
            # This is a placeholder for rate limiting logic
            return f(*args, **kwargs)
        return decorated_function
    return decorator