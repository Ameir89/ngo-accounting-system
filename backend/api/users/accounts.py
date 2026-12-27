# backend/api/users/accounts.py
"""User accounts: list, create, read, update."""
import json
from datetime import timedelta
from flask import g, jsonify, request
from models import AuditLog, Role, User, db
from services.audit_service import log_audit_trail
from services.session_service import revoke_user_sessions
from services.token_service import revoke_all_user_tokens
from sqlalchemy import and_, func, or_
from utils.clock import utcnow
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.permissions import role_permission_set
from utils.query_params import parse_bool
from utils.validators import validate_email, validate_password
from werkzeug.security import generate_password_hash
from .blueprint import users_bp, validator
from .guards import _account_lock_iso, _beyond_actor, _is_user_admin, _target_guard


@users_bp.route('', methods=['GET'])
@check_permission('user_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    search={'type': str},
    role_id={'type': int, 'min': 1},
    is_active={'type': bool}
)
def get_users():
    """Get list of users with comprehensive filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search')
    role_id = request.args.get('role_id', type=int)
    is_active = request.args.get('is_active')
    
    # Optimized query with joins to avoid N+1 queries
    query = User.query.join(Role)
    
    # Apply filters
    if search:
        query = query.filter(or_(
            User.username.ilike(f'%{search}%'),
            User.email.ilike(f'%{search}%'),
            User.first_name.ilike(f'%{search}%'),
            User.last_name.ilike(f'%{search}%'),
            func.concat(User.first_name, ' ', User.last_name).ilike(f'%{search}%')
        ))
    
    if role_id:
        query = query.filter(User.role_id == role_id)
    
    if is_active is not None:
        query = query.filter(User.is_active == parse_bool(is_active))
    
    users = query.order_by(User.first_name, User.last_name).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    users_data = []
    for user in users.items:
        # Get user activity statistics
        login_count = AuditLog.query.filter(
            and_(
                AuditLog.user_id == user.id,
                AuditLog.action == 'LOGIN_SUCCESS',
                AuditLog.timestamp >= utcnow() - timedelta(days=30)
            )
        ).count()
        
        # Parse user permissions
        try:
            user_permissions = json.loads(user.role.permissions or '[]')
        except:
            user_permissions = []
        
        users_data.append({
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'personal_info': {
                'first_name': user.first_name,
                'last_name': user.last_name,
                'full_name': f"{user.first_name} {user.last_name}",
                'phone': user.phone
            },
            'account_info': {
                'role': {
                    'id': user.role.id,
                    'name': user.role.name,
                    'description': user.role.description
                },
                'language': user.language,
                'is_active': user.is_active,
                'created_at': user.created_at.isoformat(),
                'last_login': user.last_login.isoformat() if user.last_login else None,
                'org_unit_id': user.org_unit_id,
                'data_scope': user.data_scope or 'all',
                'two_factor_enabled': bool(user.two_factor_enabled),
                'must_change_password': bool(user.must_change_password),
                'locked_until': _account_lock_iso(user)
            },
            'statistics': {
                'login_count_30d': login_count,
                'permission_count': len(user_permissions),
                'has_admin_access': '*' in user_permissions or user.role.name == 'Administrator'
            }
        })
    
    return jsonify({
        'users': users_data,
        'pagination': {
            'total': users.total,
            'pages': users.pages,
            'current_page': page,
            'per_page': per_page,
            'has_next': users.has_next,
            'has_prev': users.has_prev
        },
        'summary': {
            'total_users': users.total,
            'active_users': User.query.filter_by(is_active=True).count(),
            'inactive_users': User.query.filter_by(is_active=False).count()
        }
    })

@users_bp.route('', methods=['POST'])
@check_permission('user_create')
def create_user():
    """Create a new user with comprehensive validation"""
    data = request.get_json()
    
    # Validate required fields
    required_fields = ['username', 'email', 'password', 'first_name', 'last_name', 'role_id']
    missing_fields = [field for field in required_fields if not data.get(field)]
    if missing_fields:
        return jsonify({
            'message': 'Missing required fields',
            'missing_fields': missing_fields
        }), 400
    
    # Validate username format and uniqueness
    username = data['username'].strip().lower()
    if len(username) < 3 or len(username) > 50:
        return jsonify({'message': 'Username must be between 3 and 50 characters'}), 400
    
    if not username.replace('_', '').replace('-', '').isalnum():
        return jsonify({'message': 'Username can only contain letters, numbers, underscores, and hyphens'}), 400
    
    if User.query.filter_by(username=username).first():
        return jsonify({'message': 'Username already exists'}), 400
    
    # Validate email
    email = data['email'].strip().lower()
    if not validate_email(email):
        return jsonify({'message': 'Invalid email format'}), 400
    
    if User.query.filter_by(email=email).first():
        return jsonify({'message': 'Email already exists'}), 400
    
    # Validate password strength
    if not validate_password(data['password']):
        return jsonify({
            'message': 'Password does not meet security requirements',
            'requirements': [
                'At least 8 characters long',
                'Contains uppercase and lowercase letters',
                'Contains at least one number',
                'Contains at least one special character (!@#$%^&*(),.?":{}|<>)'
            ]
        }), 400
    
    # Validate role exists and is active
    role = db.session.get(Role, data['role_id'])
    if not role:
        return jsonify({'message': 'Invalid role specified'}), 400
    refused = _beyond_actor(role_permission_set(role), 'assign this role')
    if refused:
        return refused
    
    # Validate names
    first_name = data['first_name'].strip()
    last_name = data['last_name'].strip()
    if not first_name or not last_name:
        return jsonify({'message': 'First name and last name are required'}), 400
    
    if len(first_name) > 50 or len(last_name) > 50:
        return jsonify({'message': 'Names must be less than 50 characters'}), 400
    
    # Validate optional fields
    phone = data.get('phone', '').strip()
    if phone and len(phone) > 20:
        return jsonify({'message': 'Phone number must be less than 20 characters'}), 400
    
    language = data.get('language', 'en')
    if language not in ['en', 'ar']:
        return jsonify({'message': 'Language must be "en" or "ar"'}), 400
    
    try:
        # Create user
        user = User(
            username=username,
            email=email,
            password=generate_password_hash(data['password']),
            first_name=first_name,
            last_name=last_name,
            phone=phone if phone else None,
            role_id=data['role_id'],
            language=language,
            is_active=True,
            # The administrator chose this password: the user replaces it at
            # first login unless the administrator says otherwise.
            must_change_password=bool(data.get('must_change_password', True)),
        )
        
        db.session.add(user)
        db.session.commit()
        
        log_audit_trail('users', user.id, 'INSERT', new_values={
            'username': user.username,
            'email': user.email,
            'role_name': role.name,
            'created_by': g.current_user.username
        })
        
        return jsonify({
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': f"{user.first_name} {user.last_name}",
            'role_name': role.name,
            'is_active': user.is_active,
            'message': 'User created successfully'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to create user',
            'request_id': internal_error_reference(e)
        }), 500

@users_bp.route('/<int:user_id>', methods=['GET'])
@check_permission('user_read')
def get_user(user_id):
    """Get detailed user information"""
    user = db.get_or_404(User, user_id)
    
    # Get user activity history
    recent_activities = AuditLog.query.filter_by(user_id=user.id).order_by(
        AuditLog.timestamp.desc()
    ).limit(10).all()
    
    activity_data = []
    for activity in recent_activities:
        activity_data.append({
            'id': activity.id,
            'action': activity.action,
            'table_name': activity.table_name,
            'timestamp': activity.timestamp.isoformat(),
            'ip_address': activity.ip_address
        })
    
    # Get login statistics
    login_stats = {
        'last_30_days': AuditLog.query.filter(
            and_(
                AuditLog.user_id == user.id,
                AuditLog.action == 'LOGIN_SUCCESS',
                AuditLog.timestamp >= utcnow() - timedelta(days=30)
            )
        ).count(),
        'last_7_days': AuditLog.query.filter(
            and_(
                AuditLog.user_id == user.id,
                AuditLog.action == 'LOGIN_SUCCESS',
                AuditLog.timestamp >= utcnow() - timedelta(days=7)
            )
        ).count()
    }
    
    # Parse permissions
    try:
        user_permissions = json.loads(user.role.permissions or '[]')
    except:
        user_permissions = []
    
    return jsonify({
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'personal_info': {
                'first_name': user.first_name,
                'last_name': user.last_name,
                'full_name': f"{user.first_name} {user.last_name}",
                'phone': user.phone
            },
            'account_info': {
                'role': {
                    'id': user.role.id,
                    'name': user.role.name,
                    'description': user.role.description,
                    'permissions': user_permissions
                },
                'language': user.language,
                'is_active': user.is_active,
                'created_at': user.created_at.isoformat(),
                'last_login': user.last_login.isoformat() if user.last_login else None,
                'org_unit_id': user.org_unit_id,
                'data_scope': user.data_scope or 'all',
                'two_factor_enabled': bool(user.two_factor_enabled),
                'must_change_password': bool(user.must_change_password),
                'locked_until': _account_lock_iso(user)
            }
        },
        'activity': {
            'login_statistics': login_stats,
            'recent_activities': activity_data
        }
    })

@users_bp.route('/<int:user_id>', methods=['PUT'])
@check_permission('user_update')
def update_user(user_id):
    """Update user information with security checks"""
    user = db.get_or_404(User, user_id)
    current_user = g.current_user
    
    # Security check: users can only update their own profile unless they're admin
    if user.id != current_user.id and not _is_user_admin(current_user):
        return jsonify({'message': 'Insufficient permissions to update this user'}), 403
    refused = _target_guard(user, 'change this user')
    if refused:
        return refused
    
    old_values = {
        'username': user.username,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'phone': user.phone,
        'role_id': user.role_id,
        'is_active': user.is_active
    }
    
    data = request.get_json()
    
    # Validate email if being updated
    if 'email' in data and data['email'] != user.email:
        email = data['email'].strip().lower()
        if not validate_email(email):
            return jsonify({'message': 'Invalid email format'}), 400
        
        # Check for duplicate email
        existing_user = User.query.filter(
            User.email == email,
            User.id != user_id
        ).first()
        if existing_user:
            return jsonify({'message': 'Email already exists'}), 400
        
        user.email = email
    
    # Update basic info
    if 'first_name' in data:
        first_name = data['first_name'].strip()
        if not first_name or len(first_name) > 50:
            return jsonify({'message': 'Invalid first name'}), 400
        user.first_name = first_name
    
    if 'last_name' in data:
        last_name = data['last_name'].strip()
        if not last_name or len(last_name) > 50:
            return jsonify({'message': 'Invalid last name'}), 400
        user.last_name = last_name
    
    if 'phone' in data:
        phone = data['phone'].strip() if data['phone'] else None
        if phone and len(phone) > 20:
            return jsonify({'message': 'Phone number too long'}), 400
        user.phone = phone
    
    if 'language' in data:
        if data['language'] not in ['en', 'ar']:
            return jsonify({'message': 'Invalid language'}), 400
        user.language = data['language']
    
    # Admin-only updates
    is_admin = _is_user_admin(current_user)
    
    if 'role_id' in data and is_admin:
        role = db.session.get(Role, data['role_id'])
        if not role:
            return jsonify({'message': 'Invalid role'}), 400
        refused = _beyond_actor(role_permission_set(role), 'assign this role')
        if refused:
            return refused
        user.role_id = data['role_id']
    elif 'role_id' in data and not is_admin:
        return jsonify({'message': 'Insufficient permissions to change role'}), 403
    
    if 'is_active' in data and is_admin:
        # Prevent admin from deactivating themselves
        if user.id == current_user.id and not data['is_active']:
            return jsonify({'message': 'Cannot deactivate your own account'}), 400
        user.is_active = data['is_active']
        if not user.is_active:
            revoke_user_sessions(user.id)
            revoke_all_user_tokens(user.id, commit=False)
    elif 'is_active' in data and not is_admin:
        return jsonify({'message': 'Insufficient permissions to change account status'}), 403
    
    try:
        db.session.commit()
        
        new_values = {
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'phone': user.phone,
            'role_id': user.role_id,
            'is_active': user.is_active
        }
        
        log_audit_trail('users', user.id, 'UPDATE', 
                       old_values=old_values, new_values=new_values)
        
        return jsonify({
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': f"{user.first_name} {user.last_name}",
            'role_name': user.role.name,
            'is_active': user.is_active,
            'message': 'User updated successfully'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to update user',
            'request_id': internal_error_reference(e)
        }), 500
