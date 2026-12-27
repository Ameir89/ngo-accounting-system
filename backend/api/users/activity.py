# backend/api/users/activity.py
"""A user's activity log and effective permissions."""
import json
from datetime import datetime, timedelta
from flask import g, jsonify, request
from models import AuditLog, User, db
from sqlalchemy import func
from utils.decorators import check_permission
from .blueprint import users_bp, validator
from .guards import _is_user_admin


@users_bp.route('/<int:user_id>/activity', methods=['GET'])
@check_permission('user_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    action_type={'type': str},
    start_date={'type': str},
    end_date={'type': str}
)
def get_user_activity(user_id):
    """Get detailed user activity log"""
    user = db.get_or_404(User, user_id)
    current_user = g.current_user
    
    # Security check: users can only view their own activity unless they're admin
    is_admin = _is_user_admin(current_user)
    if user.id != current_user.id and not is_admin:
        return jsonify({'message': 'Insufficient permissions to view this user\'s activity'}), 403
    
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    action_type = request.args.get('action_type')
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    
    # Build query
    query = AuditLog.query.filter_by(user_id=user_id)
    
    # Apply filters
    if action_type:
        query = query.filter(AuditLog.action.ilike(f'%{action_type}%'))
    
    if start_date_str:
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
            query = query.filter(AuditLog.timestamp >= start_date)
        except ValueError:
            return jsonify({'message': 'Invalid start_date format. Use YYYY-MM-DD'}), 400
    
    if end_date_str:
        try:
            # The whole end day is included
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(AuditLog.timestamp < end_date)
        except ValueError:
            return jsonify({'message': 'Invalid end_date format. Use YYYY-MM-DD'}), 400
    
    activities = query.order_by(AuditLog.timestamp.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    activities_data = []
    for activity in activities.items:
        # Parse old and new values if they exist
        old_values = None
        new_values = None
        
        try:
            if activity.old_values:
                old_values = json.loads(activity.old_values)
        except:
            pass
        
        try:
            if activity.new_values:
                new_values = json.loads(activity.new_values)
        except:
            pass
        
        activities_data.append({
            'id': activity.id,
            'action': activity.action,
            'table_name': activity.table_name,
            'record_id': activity.record_id,
            'timestamp': activity.timestamp.isoformat(),
            'ip_address': activity.ip_address,
            'user_agent': activity.user_agent,
            'old_values': old_values,
            'new_values': new_values
        })
    
    # Activity summary
    activity_summary = db.session.query(
        AuditLog.action,
        func.count(AuditLog.id).label('count')
    ).filter_by(user_id=user_id).group_by(AuditLog.action).all()
    
    summary_data = {action: count for action, count in activity_summary}
    
    return jsonify({
        'user': {
            'id': user.id,
            'username': user.username,
            'full_name': f"{user.first_name} {user.last_name}"
        },
        'activities': activities_data,
        'pagination': {
            'total': activities.total,
            'pages': activities.pages,
            'current_page': page,
            'per_page': per_page
        },
        'summary': {
            'activity_counts': summary_data,
            'total_activities': activities.total
        }
    })

@users_bp.route('/<int:user_id>/permissions', methods=['GET'])
@check_permission('user_read')
def get_user_permissions(user_id):
    """Get detailed user permissions breakdown"""
    user = db.get_or_404(User, user_id)
    
    try:
        user_permissions = json.loads(user.role.permissions or '[]')
    except:
        user_permissions = []
    
    # Define all possible permissions with descriptions
    all_permissions = {
        # Account permissions
        'account_create': 'Create new accounts',
        'account_read': 'View accounts',
        'account_update': 'Update account information',
        'account_delete': 'Delete accounts',
        
        # Journal permissions
        'journal_create': 'Create journal entries',
        'journal_read': 'View journal entries',
        'journal_update': 'Update journal entries',
        'journal_delete': 'Delete journal entries',
        'journal_post': 'Post journal entries',
        
        # Report permissions
        'reports_read': 'View financial reports',
        'reports_export': 'Export reports',
        
        # User management
        'user_create': 'Create new users',
        'user_read': 'View user information',
        'user_update': 'Update user information',
        'user_delete': 'Delete users',
        'user_admin': 'Full user administration',
        
        # Grant management
        'grant_create': 'Create grants',
        'grant_read': 'View grants',
        'grant_update': 'Update grants',
        'grant_delete': 'Delete grants',
        
        # Other permissions
        'dashboard_read': 'Access dashboard',
        'audit_read': 'View audit logs',
        'system_admin': 'System administration',
        '*': 'Full system access (Administrator)'
    }
    
    # Determine effective permissions
    if '*' in user_permissions:
        effective_permissions = list(all_permissions.keys())
    else:
        effective_permissions = user_permissions
    
    permissions_breakdown = []
    for perm in effective_permissions:
        permissions_breakdown.append({
            'permission': perm,
            'description': all_permissions.get(perm, 'Custom permission'),
            'granted_directly': perm in user_permissions,
            'granted_via_admin': '*' in user_permissions and perm != '*'
        })
    
    return jsonify({
        'user': {
            'id': user.id,
            'username': user.username,
            'role_name': user.role.name
        },
        'permissions': {
            'role_permissions': user_permissions,
            'effective_permissions': effective_permissions,
            'permissions_breakdown': permissions_breakdown,
            'is_admin': '*' in user_permissions,
            'total_permissions': len(effective_permissions)
        }
    })
