# backend/api/users/analytics.py
"""User analytics."""
from datetime import timedelta
from flask import jsonify
from models import AuditLog, Role, User, db
from sqlalchemy import and_, func
from utils.clock import utcnow
from utils.decorators import check_permission
from .blueprint import users_bp


@users_bp.route('/analytics', methods=['GET'])
@check_permission('user_read')
def get_user_analytics():
    """Get user management analytics"""
    
    # Overall statistics
    total_users = User.query.count()
    active_users = User.query.filter_by(is_active=True).count()
    inactive_users = total_users - active_users
    
    # Users by role
    users_by_role = db.session.query(
        Role.name,
        func.count(User.id).label('user_count')
    ).join(User).group_by(Role.name).all()
    
    # Recent registrations (last 30 days)
    recent_registrations = User.query.filter(
        User.created_at >= utcnow() - timedelta(days=30)
    ).count()
    
    # Login activity (last 30 days)
    active_users_30d = db.session.query(func.count(func.distinct(AuditLog.user_id))).filter(
        and_(
            AuditLog.action == 'LOGIN_SUCCESS',
            AuditLog.timestamp >= utcnow() - timedelta(days=30)
        )
    ).scalar() or 0
    
    return jsonify({
        'overview': {
            'total_users': total_users,
            'active_users': active_users,
            'inactive_users': inactive_users,
            'activity_rate': (active_users_30d / total_users * 100) if total_users > 0 else 0
        },
        'users_by_role': [
            {'role_name': role.name, 'user_count': role.user_count}
            for role in users_by_role
        ],
        'recent_activity': {
            'registrations_30d': recent_registrations,
            'active_users_30d': active_users_30d
        },
        'generated_at': utcnow().isoformat()
    })
