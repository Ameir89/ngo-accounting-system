# backend/api/users/roles.py
"""Roles, their permissions and two-factor requirement; resetting a user's 2FA."""
import json
from flask import g, jsonify, request
from models import Role, User, db
from services.audit_service import log_audit_trail
from services.session_service import revoke_user_sessions
from services.token_service import revoke_all_user_tokens
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.permissions import role_permission_set
from utils.schemas import RoleTwoFactorSchema, use_schema
from .blueprint import users_bp
from .guards import _beyond_actor, _target_guard, _validated_permission_list


@users_bp.route('/roles', methods=['GET'])
@check_permission('user_read')
def get_roles():
    """Get list of all roles"""
    roles = Role.query.order_by(Role.name).all()
    
    roles_data = []
    for role in roles:
        try:
            role_permissions = json.loads(role.permissions or '[]')
        except:
            role_permissions = []
        
        # Count users with this role
        user_count = User.query.filter_by(role_id=role.id).count()
        
        roles_data.append({
            'id': role.id,
            'name': role.name,
            'description': role.description,
            'permissions': role_permissions,
            'permission_count': len(role_permissions),
            'user_count': user_count,
            'is_admin_role': '*' in role_permissions,
            'require_two_factor': bool(role.require_two_factor),
            'created_at': role.created_at.isoformat()
        })
    
    return jsonify({
        'roles': roles_data,
        'total_roles': len(roles_data)
    })

@users_bp.route('/roles', methods=['POST'])
@check_permission('user_admin')
def create_role():
    """Create a new role"""
    data = request.get_json()
    
    # Validate required fields
    if not data.get('name'):
        return jsonify({'message': 'Role name is required'}), 400
    
    # Check for duplicate role name
    if Role.query.filter_by(name=data['name']).first():
        return jsonify({'message': 'Role name already exists'}), 400
    
    # Validate permissions
    permissions, error = _validated_permission_list(data.get('permissions', []))
    if error:
        return error
    refused = _beyond_actor(permissions, 'create this role')
    if refused:
        return refused
    
    try:
        role = Role(
            name=data['name'],
            description=data.get('description', ''),
            permissions=json.dumps(permissions),
            require_two_factor=bool(data.get('require_two_factor', False))
        )
        
        db.session.add(role)
        db.session.commit()
        
        log_audit_trail('roles', role.id, 'INSERT', new_values={
            'name': role.name,
            'permissions_count': len(permissions)
        })
        
        return jsonify({
            'id': role.id,
            'name': role.name,
            'description': role.description,
            'permissions': permissions,
            'message': 'Role created successfully'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to create role',
            'request_id': internal_error_reference(e)
        }), 500

@users_bp.route('/roles/<int:role_id>', methods=['PUT'])
@check_permission('user_admin')
def update_role(role_id):
    """Update role information"""
    role = db.get_or_404(Role, role_id)
    
    # Prevent modification of default Administrator role
    if role.name == 'Administrator':
        return jsonify({'message': 'Cannot modify the default Administrator role'}), 400
    refused = _beyond_actor(role_permission_set(role), 'change this role')
    if refused:
        return refused
    
    old_values = {
        'name': role.name,
        'description': role.description,
        'permissions': role.permissions
    }
    
    data = request.get_json()
    
    # Update fields
    if 'name' in data:
        # Check for duplicate name
        existing_role = Role.query.filter(
            Role.name == data['name'],
            Role.id != role_id
        ).first()
        if existing_role:
            return jsonify({'message': 'Role name already exists'}), 400
        role.name = data['name']
    
    if 'description' in data:
        role.description = data['description']
    
    if 'permissions' in data:
        permissions, error = _validated_permission_list(data['permissions'])
        if error:
            db.session.rollback()
            return error
        refused = _beyond_actor(permissions, 'give this role these permissions')
        if refused:
            db.session.rollback()
            return refused
        role.permissions = json.dumps(permissions)
    
    try:
        db.session.commit()
        
        new_values = {
            'name': role.name,
            'description': role.description,
            'permissions': role.permissions
        }
        
        log_audit_trail('roles', role.id, 'UPDATE', 
                       old_values=old_values, new_values=new_values)
        
        return jsonify({
            'id': role.id,
            'name': role.name,
            'description': role.description,
            'permissions': json.loads(role.permissions or '[]'),
            'message': 'Role updated successfully'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to update role',
            'request_id': internal_error_reference(e)
        }), 500

@users_bp.route('/roles/<int:role_id>/two-factor', methods=['PUT'])
@check_permission('user_admin')
@use_schema(RoleTwoFactorSchema)
def set_role_two_factor(role_id):
    """Require (or stop requiring) 2FA for a role. Works for Administrator too.

    Users of the role who have not turned 2FA on keep signing in, but every
    permission-protected endpoint answers 403 two_factor_setup_required until
    they do.
    """
    role = db.session.get(Role, role_id)
    if role is None:
        return jsonify({'message': 'Role not found'}), 404
    refused = _beyond_actor(role_permission_set(role), 'change this role')
    if refused:
        return refused
    data = request.validated_data
    old = bool(role.require_two_factor)
    role.require_two_factor = data['required']
    log_audit_trail('roles', role.id, 'UPDATE', old_values={'require_two_factor': old},
                    new_values={'require_two_factor': role.require_two_factor})
    db.session.commit()
    pending = User.query.filter_by(role_id=role.id, is_active=True, two_factor_enabled=False).count()
    return jsonify({'id': role.id, 'name': role.name, 'require_two_factor': role.require_two_factor,
                    'users_without_two_factor': pending if role.require_two_factor else 0})


@users_bp.route('/<int:user_id>/two-factor/reset', methods=['POST'])
@check_permission('user_admin')
def reset_user_two_factor(user_id):
    """Turn 2FA off for a user who lost their device, and end their sessions."""
    from services import two_factor_service
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({'message': 'User not found'}), 404
    refused = _target_guard(user, "reset this user's two-factor authentication")
    if refused:
        return refused
    was_enabled = bool(user.two_factor_enabled)
    two_factor_service.disable(user)
    revoke_user_sessions(user.id)
    revoke_all_user_tokens(user.id, commit=False)
    log_audit_trail('users', user.id, 'TWO_FACTOR_RESET',
                    old_values={'two_factor_enabled': was_enabled},
                    new_values={'two_factor_enabled': False, 'reset_by': g.current_user.id})
    db.session.commit()
    return jsonify({'message': 'Two-factor authentication reset; the user must set it up again',
                    'user_id': user.id})
