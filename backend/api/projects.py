# backend/api/projects.py - Project Management API
from flask import Blueprint, request, jsonify, g
from flask_jwt_extended import jwt_required
from sqlalchemy import or_, func
from datetime import datetime, date
from decimal import Decimal
from models import db, Project, CostCenter, Grant, Budget, JournalEntryLine, JournalEntry
from utils.decorators import check_permission
from services import scope_service
from utils.query_params import parse_bool
from utils.request_validator import RequestValidator
from services.audit_service import log_audit_trail
from utils.numbering import next_number
from services.actuals_service import actual_expenses_by, actual_expenses_map, project_actual

projects_bp = Blueprint('projects', __name__)
validator = RequestValidator()

def _project_status(project):
    if project.status in ('closed', 'on_hold', 'planning'):
        return project.status
    if not project.is_active:
        return 'inactive'
    if project.end_date and project.end_date < date.today():
        return 'completed'
    return 'active'


def _serialize_project(project, total_expenses):
    budget = project.budget_amount or Decimal('0')
    return {
        'id': project.id,
        'code': project.code,
        'name': project.name,
        'name_ar': project.name_ar,
        'description': project.description,
        'start_date': project.start_date.isoformat() if project.start_date else None,
        'end_date': project.end_date.isoformat() if project.end_date else None,
        'budget_amount': float(budget),
        'total_expenses': float(total_expenses),
        'budget_utilization': float(total_expenses / budget * 100) if budget > 0 else 0.0,
        'remaining_budget': float(budget - total_expenses),
        'cost_center_id': project.cost_center_id,
        'cost_center_name': project.cost_center.name if project.cost_center else None,
        'status': _project_status(project),
        'lifecycle_status': project.status,
        'manager_id': project.manager_id,
        'org_unit_id': project.org_unit_id,
        'closed_at': project.closed_at.isoformat() if project.closed_at else None,
        'is_active': project.is_active,
        'created_at': project.created_at.isoformat() if project.created_at else None
    }


def _parse_project_dates(data, project=None):
    """Return (start_date, end_date, error_message)."""
    try:
        start = datetime.strptime(data['start_date'], '%Y-%m-%d').date() if data.get('start_date') else None
        end = datetime.strptime(data['end_date'], '%Y-%m-%d').date() if data.get('end_date') else None
    except (TypeError, ValueError):
        return None, None, 'Dates must use YYYY-MM-DD'
    if project is not None:
        start = start if 'start_date' in data else project.start_date
        end = end if 'end_date' in data else project.end_date
    if start and end and end < start:
        return None, None, 'End date cannot be before start date'
    return start, end, None


def _parse_budget_amount(value):
    """Return (Decimal or None, error_message)."""
    if value in (None, ''):
        return None, None
    try:
        amount = Decimal(str(value))
    except Exception:
        return None, 'budget_amount must be a number'
    if amount < 0:
        return None, 'budget_amount cannot be negative'
    return amount, None


@projects_bp.route('', methods=['GET'])
@check_permission('project_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    search={'type': str},
    is_active={'type': bool},
    cost_center_id={'type': int}
)
def get_projects():
    """Get list of projects with pagination and filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search')
    is_active = request.args.get('is_active')
    cost_center_id = request.args.get('cost_center_id', type=int)
    
    query = Project.query.join(CostCenter, Project.cost_center_id == CostCenter.id, isouter=True)
    query = scope_service.filter_projects(query)
    
    if search:
        query = query.filter(or_(
            Project.name.contains(search),
            Project.code.contains(search),
            Project.description.contains(search)
        ))
    
    if is_active is not None:
        query = query.filter(Project.is_active == parse_bool(is_active))
    
    if cost_center_id:
        query = query.filter(Project.cost_center_id == cost_center_id)
    
    projects = query.order_by(Project.code).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    # Actual expenditure of the whole page in one query (services/actuals_service.py)
    actuals = actual_expenses_map(JournalEntryLine.project_id,
                                  project_ids=[project.id for project in projects.items])

    projects_data = [_serialize_project(project, actuals.get(project.id, Decimal('0')))
                     for project in projects.items]
    
    return jsonify({
        'projects': projects_data,
        'total': projects.total,
        'pages': projects.pages,
        'current_page': page
    })

@projects_bp.route('', methods=['POST'])
@check_permission('project_create')
def create_project():
    """Create a new project"""
    data = request.get_json(silent=True) or {}
    
    # Validate required fields
    required_fields = ['name', 'cost_center_id']
    for field in required_fields:
        if not data.get(field):
            return jsonify({'message': f'{field} is required'}), 400
    
    # Verify cost center exists
    cost_center = CostCenter.query.get(data['cost_center_id'])
    if not cost_center:
        return jsonify({'message': 'Cost center not found'}), 400
    
    # Generate project code
    project_code = next_number(Project.code, f"{cost_center.code}-P", 3)
    
    # Check if project code already exists
    if Project.query.filter_by(code=project_code).first():
        return jsonify({'message': 'Project code already exists'}), 400
    
    start_date, end_date, error = _parse_project_dates(data)
    if error:
        return jsonify({'message': error}), 400
    budget_amount, error = _parse_budget_amount(data.get('budget_amount'))
    if error:
        return jsonify({'message': error}), 400
    
    project = Project(
        code=project_code,
        name=data['name'],
        name_ar=data.get('name_ar'),
        description=data.get('description'),
        start_date=start_date,
        end_date=end_date,
        budget_amount=budget_amount,
        cost_center_id=data['cost_center_id']
    )
    
    db.session.add(project)
    db.session.commit()
    
    log_audit_trail('projects', project.id, 'INSERT', new_values={
        'code': project.code,
        'name': project.name,
        'cost_center_id': project.cost_center_id
    })
    
    return jsonify({
        'id': project.id,
        'code': project.code,
        'name': project.name,
        'cost_center_name': project.cost_center.name,
        'message': 'Project created successfully'
    }), 201

@projects_bp.route('/<int:project_id>', methods=['GET'])
@check_permission('project_read')
def get_project(project_id):
    project = scope_service.require_project_visible(db.session.get(Project, project_id))
    if project is None:
        return jsonify({'message': 'Project not found'}), 404
    body = _serialize_project(project, project_actual(project))
    body['grants'] = [{
        'id': grant.id,
        'grant_number': grant.grant_number,
        'title': grant.title,
        'amount': float(grant.amount),
        'status': grant.status.value if grant.status else None,
    } for grant in project.grants]
    body['budgets'] = [{
        'id': budget.id,
        'name': budget.name,
        'budget_year': budget.budget_year,
        'total_budget': float(budget.total_budget or 0),
    } for budget in project.budgets]
    return jsonify(body)


@projects_bp.route('/<int:project_id>', methods=['PUT'])
@check_permission('project_update')
def update_project(project_id):
    project = scope_service.require_project_visible(db.session.get(Project, project_id))
    if project is None:
        return jsonify({'message': 'Project not found'}), 404
    data = request.get_json(silent=True) or {}

    if 'name' in data and not str(data['name'] or '').strip():
        return jsonify({'message': 'name cannot be empty'}), 400
    if 'cost_center_id' in data and not db.session.get(CostCenter, data['cost_center_id'] or 0):
        return jsonify({'message': 'Cost center not found'}), 400
    start_date, end_date, error = _parse_project_dates(data, project)
    if error:
        return jsonify({'message': error}), 400
    budget_amount, error = _parse_budget_amount(data.get('budget_amount'))
    if error:
        return jsonify({'message': error}), 400

    old_values = {'name': project.name, 'cost_center_id': project.cost_center_id,
                  'budget_amount': project.budget_amount, 'is_active': project.is_active,
                  'start_date': project.start_date, 'end_date': project.end_date}
    for field in ('name', 'name_ar', 'description', 'cost_center_id'):
        if field in data:
            setattr(project, field, data[field])
    if 'is_active' in data:
        project.is_active = bool(data['is_active'])
    if 'budget_amount' in data:
        project.budget_amount = budget_amount
    project.start_date, project.end_date = start_date, end_date

    log_audit_trail('projects', project.id, 'UPDATE', old_values=old_values, new_values={
        'name': project.name, 'cost_center_id': project.cost_center_id,
        'budget_amount': project.budget_amount, 'is_active': project.is_active,
        'start_date': project.start_date, 'end_date': project.end_date,
    }, commit=False)
    db.session.commit()
    return jsonify({**_serialize_project(project, project_actual(project)),
                    'message': 'Project updated successfully'})


@projects_bp.route('/<int:project_id>', methods=['DELETE'])
@check_permission('project_delete')
def delete_project(project_id):
    """Delete a project that nothing refers to; otherwise deactivate it instead."""
    project = scope_service.require_project_visible(db.session.get(Project, project_id))
    if project is None:
        return jsonify({'message': 'Project not found'}), 404
    in_use = {
        'journal_entry_lines': JournalEntryLine.query.filter_by(project_id=project.id).count(),
        'grants': Grant.query.filter_by(project_id=project.id).count(),
        'budgets': Budget.query.filter_by(project_id=project.id).count(),
    }
    if any(in_use.values()):
        return jsonify({'message': 'Project is in use and cannot be deleted; deactivate it instead',
                        'references': in_use}), 409
    log_audit_trail('projects', project.id, 'DELETE',
                    old_values={'code': project.code, 'name': project.name}, commit=False)
    db.session.delete(project)
    db.session.commit()
    return jsonify({'message': 'Project deleted successfully'})


@projects_bp.route('/<int:project_id>/expenses', methods=['GET'])
@check_permission('project_read')
def get_project_expenses(project_id):
    """Get detailed expense report for a project"""
    project = scope_service.require_project_visible(Project.query.get_or_404(project_id))
    
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    try:
        period_start = datetime.strptime(start_date, '%Y-%m-%d').date() if start_date else None
        period_end = datetime.strptime(end_date, '%Y-%m-%d').date() if end_date else None
    except ValueError:
        return jsonify({'message': 'Dates must use YYYY-MM-DD'}), 400

    from models import Account
    expenses_by_account = actual_expenses_by(
        Account.id, Account.code, Account.name,
        project_id=project_id, start_date=period_start, end_date=period_end,
    )
    
    expenses_data = []
    total_expenses = Decimal('0')
    
    for expense in sorted(expenses_by_account, key=lambda row: row[1]):
        total_expenses += expense.actual
        expenses_data.append({
            'account_id': expense[0],
            'account_code': expense[1],
            'account_name': expense[2],
            'amount': float(expense.actual),
            'transaction_count': expense.line_count,
            'percentage_of_total': 0  # Will be calculated after we have total
        })
    
    # Calculate percentages
    for expense in expenses_data:
        if total_expenses > 0:
            expense['percentage_of_total'] = (expense['amount'] / float(total_expenses)) * 100
    
    return jsonify({
        'project': {
            'id': project.id,
            'code': project.code,
            'name': project.name,
            'budget_amount': float(project.budget_amount or 0)
        },
        'total_expenses': float(total_expenses),
        'budget_remaining': float((project.budget_amount or 0) - total_expenses),
        'budget_utilization': float((total_expenses / (project.budget_amount or 1)) * 100) if project.budget_amount else 0,
        'expenses_by_account': expenses_data,
        'period': {
            'start_date': start_date,
            'end_date': end_date
        }
    })


# ---------------------------------------------------------------- activities (G14, work plan G23)

ACTIVITY_STATUSES = ('planned', 'in_progress', 'completed', 'cancelled')


def _serialize_activity(activity):
    return {'id': activity.id, 'project_id': activity.project_id, 'code': activity.code, 'name': activity.name,
            'is_active': activity.is_active, 'description': activity.description,
            'start_date': activity.start_date.isoformat() if activity.start_date else None,
            'end_date': activity.end_date.isoformat() if activity.end_date else None,
            'planned_budget': float(activity.planned_budget or 0),
            'responsible_user_id': activity.responsible_user_id, 'status': activity.status,
            'progress_pct': float(activity.progress_pct or 0)}


def _apply_activity_plan(activity, data):
    """Work plan fields; returns an error message or None."""
    from models import User
    try:
        for field in ('start_date', 'end_date'):
            if field in data:
                setattr(activity, field, datetime.strptime(data[field], '%Y-%m-%d').date() if data[field] else None)
    except (TypeError, ValueError):
        return 'Dates must use YYYY-MM-DD'
    if activity.start_date and activity.end_date and activity.end_date < activity.start_date:
        return 'end_date cannot be before start_date'
    if 'planned_budget' in data:
        amount, error = _parse_budget_amount(data['planned_budget'])
        if error:
            return error.replace('budget_amount', 'planned_budget')
        activity.planned_budget = amount or Decimal('0')
    if 'progress_pct' in data:
        try:
            pct = Decimal(str(data['progress_pct'] or 0))
        except Exception:
            return 'progress_pct must be a number'
        if pct < 0 or pct > 100:
            return 'progress_pct must be between 0 and 100'
        activity.progress_pct = pct
    if 'status' in data:
        if data['status'] not in ACTIVITY_STATUSES:
            return f'status must be one of {", ".join(ACTIVITY_STATUSES)}'
        activity.status = data['status']
        if activity.status == 'completed':
            activity.progress_pct = Decimal('100')
    if 'responsible_user_id' in data:
        if data['responsible_user_id'] in (None, ''):
            activity.responsible_user_id = None
        elif db.session.get(User, int(data['responsible_user_id'])) is None:
            return 'responsible_user_id not found'
        else:
            activity.responsible_user_id = int(data['responsible_user_id'])
    if 'description' in data:
        activity.description = data['description'] or None
    return None


@projects_bp.route('/<int:project_id>/activities', methods=['GET'])
@check_permission('project_read')
def list_project_activities(project_id):
    from models import ProjectActivity
    _visible_project_or_404(project_id)
    activities = ProjectActivity.query.filter_by(project_id=project_id).order_by(ProjectActivity.code).all()
    return jsonify({'activities': [_serialize_activity(a) for a in activities]})


@projects_bp.route('/<int:project_id>/activities', methods=['POST'])
@check_permission('project_update')
def create_project_activity(project_id):
    from models import ProjectActivity
    project = _visible_project_or_404(project_id)
    if project.status == 'closed':
        return jsonify({'message': 'The project is closed'}), 409
    data = request.get_json(silent=True) or {}
    code, name = str(data.get('code') or '').strip(), str(data.get('name') or '').strip()
    if not code or not name:
        return jsonify({'message': 'code and name are required'}), 400
    if ProjectActivity.query.filter_by(project_id=project_id, code=code).first():
        return jsonify({'message': f'Activity {code} already exists in this project'}), 409
    activity = ProjectActivity(project_id=project_id, code=code[:20], name=name[:200],
                               planned_budget=Decimal('0'), progress_pct=Decimal('0'), status='planned')
    error = _apply_activity_plan(activity, data)
    if error:
        return jsonify({'message': error}), 400
    db.session.add(activity)
    db.session.flush()
    log_audit_trail('project_activities', activity.id, 'INSERT', new_values=_serialize_activity(activity),
                    commit=False)
    db.session.commit()
    return jsonify(_serialize_activity(activity)), 201


@projects_bp.route('/activities/<int:activity_id>', methods=['PUT'])
@check_permission('project_update')
def update_project_activity(activity_id):
    from models import ProjectActivity
    activity = ProjectActivity.query.get_or_404(activity_id)
    project = _visible_project_or_404(activity.project_id)
    if project.status == 'closed':
        return jsonify({'message': 'The project is closed'}), 409
    data = request.get_json(silent=True) or {}
    old = _serialize_activity(activity)
    if 'name' in data and str(data['name']).strip():
        activity.name = str(data['name']).strip()[:200]
    if 'is_active' in data:
        activity.is_active = parse_bool(data['is_active'])
    error = _apply_activity_plan(activity, data)
    if error:
        db.session.rollback()
        return jsonify({'message': error}), 400
    log_audit_trail('project_activities', activity.id, 'UPDATE', old_values=old,
                    new_values=_serialize_activity(activity), commit=False)
    db.session.commit()
    return jsonify(_serialize_activity(activity))


def _visible_project_or_404(project_id):
    from flask import abort
    from services.scope_service import require_project_visible
    project = db.session.get(Project, project_id)
    if project is None:
        abort(404)
    require_project_visible(project)
    return project
