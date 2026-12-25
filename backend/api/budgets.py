# backend/api/budgets.py - Budget Management API
from flask import Blueprint, request, jsonify, g
from flask_jwt_extended import jwt_required
from sqlalchemy import or_, func, and_
from datetime import datetime, date
from decimal import Decimal
from models import (
    db, Budget, BudgetLine, BudgetRevision, BudgetTransfer, Project, Account, CostCenter,
    JournalEntry, JournalEntryLine, AccountType
)
from utils.decorators import check_permission
from services import scope_service
from utils.request_validator import RequestValidator
from services.audit_service import log_audit_trail
from services.financial_calculations import FinancialCalculationService
from services.actuals_service import budget_actual

budgets_bp = Blueprint('budgets', __name__)
validator = RequestValidator()

BUDGET_STATUSES = ('draft', 'submitted', 'approved')


def _current_user_id():
    user = getattr(g, 'current_user', None)
    return user.id if user else None


def _user_name(user):
    return f"{user.first_name} {user.last_name}".strip() if user else None


def _serialize_budget(budget, actual_expenses=None):
    if actual_expenses is None:
        actual_expenses = budget_actual(budget)
    total = budget.total_budget or Decimal('0')
    variance = total - actual_expenses
    return {
        'id': budget.id,
        'name': budget.name,
        'name_ar': budget.name_ar,
        'description': budget.description,
        'budget_year': budget.budget_year,
        'project_id': budget.project_id,
        'project_name': budget.project.name if budget.project else None,
        'start_date': budget.start_date.isoformat(),
        'end_date': budget.end_date.isoformat(),
        'total_budget': float(total),
        'actual_expenses': float(actual_expenses),
        'variance': float(variance),
        'variance_percentage': float(variance / total * 100) if total > 0 else 0.0,
        'utilization_percentage': float(actual_expenses / total * 100) if total > 0 else 0.0,
        'budget_lines_count': len(budget.lines),
        'status': budget.status,
        'created_by': _user_name(budget.creator),
        'created_by_id': budget.created_by,
        'submitted_by_id': budget.submitted_by,
        'submitted_by': _user_name(budget.submitter),
        'submitted_at': budget.submitted_at.isoformat() if budget.submitted_at else None,
        'approved_by': _user_name(budget.approver),
        'approved_at': budget.approved_at.isoformat() if budget.approved_at else None,
        'review_notes': budget.review_notes,
        'version': budget.version,
        'is_active': budget.is_active,
        'created_at': budget.created_at.isoformat() if budget.created_at else None
    }


def _serialize_line(line):
    return {
        'id': line.id,
        'account_id': line.account_id,
        'account_code': line.account.code if line.account else None,
        'account_name': line.account.name if line.account else None,
        'cost_center_id': line.cost_center_id,
        'cost_center_name': line.cost_center.name if line.cost_center else None,
        'budgeted_amount': float(line.budgeted_amount),
        'period_month': line.period_month,
        'notes': line.notes
    }


def _parse_date(value, field):
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').date(), None
    except (TypeError, ValueError):
        return None, f'{field} must use YYYY-MM-DD'


def _parse_amount(value, field):
    try:
        amount = Decimal(str(value))
    except Exception:
        return None, f'{field} must be a number'
    if not amount.is_finite() or amount < 0:
        return None, f'{field} cannot be negative'
    return amount.quantize(Decimal('0.01')), None


def _validate_budget_payload(data, budget=None):
    """Validate a create (budget=None) or update payload.

    Returns (values, lines, error). lines is None when the payload does not
    replace the lines. Nothing is written to the session.
    """
    def given(field):
        return field in data if budget is not None else True

    values = {}
    for field in ('name', 'budget_year', 'start_date', 'end_date'):
        if budget is None and not data.get(field):
            return None, None, f'{field} is required'
    if given('name'):
        if not str(data.get('name') or '').strip():
            return None, None, 'name is required'
        values['name'] = str(data['name']).strip()
    for field in ('name_ar', 'description'):
        if field in data:
            values[field] = data[field]
    if given('budget_year'):
        try:
            values['budget_year'] = int(data['budget_year'])
        except (TypeError, ValueError):
            return None, None, 'budget_year must be a year'
    for field in ('start_date', 'end_date'):
        if given(field):
            parsed, error = _parse_date(data.get(field), field)
            if error:
                return None, None, error
            values[field] = parsed
    start = values.get('start_date', budget.start_date if budget else None)
    end = values.get('end_date', budget.end_date if budget else None)
    if end <= start:
        return None, None, 'End date must be after start date'
    if 'project_id' in data:
        if data['project_id'] and not db.session.get(Project, data['project_id']):
            return None, None, 'Project not found'
        values['project_id'] = data['project_id'] or None
    if 'is_active' in data:
        values['is_active'] = bool(data['is_active'])

    lines = None
    if 'budget_lines' in data:
        lines = []
        for index, line in enumerate(data.get('budget_lines') or [], start=1):
            account = db.session.get(Account, line.get('account_id') or 0)
            if account is None:
                return None, None, f'Line {index}: account not found'
            if line.get('cost_center_id') and not db.session.get(CostCenter, line['cost_center_id']):
                return None, None, f'Line {index}: cost center not found'
            amount, error = _parse_amount(line.get('budgeted_amount'), f'Line {index}: budgeted_amount')
            if error:
                return None, None, error
            month = line.get('period_month')
            if month not in (None, '') and (not str(month).isdigit() or not 1 <= int(month) <= 12):
                return None, None, f'Line {index}: period_month must be 1-12'
            lines.append({'account_id': account.id, 'cost_center_id': line.get('cost_center_id') or None,
                          'budgeted_amount': amount,
                          'period_month': int(month) if month not in (None, '') else None,
                          'notes': line.get('notes')})
        values['total_budget'] = sum((line['budgeted_amount'] for line in lines), Decimal('0.00'))
    elif 'total_budget' in data and not (budget is not None and budget.lines):
        # A budget without lines can carry its total directly
        amount, error = _parse_amount(data['total_budget'], 'total_budget')
        if error:
            return None, None, error
        values['total_budget'] = amount
    return values, lines, None


def _audit_values(budget):
    return {'name': budget.name, 'budget_year': budget.budget_year, 'project_id': budget.project_id,
            'total_budget': budget.total_budget, 'status': budget.status,
            'start_date': budget.start_date, 'end_date': budget.end_date}


@budgets_bp.route('', methods=['GET'])
@check_permission('budget_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    budget_year={'type': int},
    project_id={'type': int},
    is_active={'type': bool},
    status={'type': str}
)
def get_budgets():
    """Get list of budgets with pagination and filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    budget_year = request.args.get('budget_year', type=int)
    project_id = request.args.get('project_id', type=int)
    is_active = request.args.get('is_active')
    status = request.args.get('status')
    
    query = Budget.query
    query = scope_service.filter_by_project_column(query, Budget.project_id)
    
    if budget_year:
        query = query.filter(Budget.budget_year == budget_year)
    if project_id:
        query = query.filter(Budget.project_id == project_id)
    if is_active is not None:
        query = query.filter(Budget.is_active == (str(is_active).lower() in ('1', 'true', 'yes')))
    if status:
        if status not in BUDGET_STATUSES:
            return jsonify({'message': f"status must be one of {', '.join(BUDGET_STATUSES)}"}), 400
        query = query.filter(Budget.status == status)
    
    budgets = query.order_by(Budget.budget_year.desc(), Budget.name).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return jsonify({
        'budgets': [_serialize_budget(budget) for budget in budgets.items],
        'total': budgets.total,
        'pages': budgets.pages,
        'current_page': page
    })


@budgets_bp.route('', methods=['POST'])
@check_permission('budget_create')
def create_budget():
    """Create a draft budget (optionally with lines)"""
    data = request.get_json(silent=True) or {}
    values, lines, error = _validate_budget_payload(data)
    if error:
        return jsonify({'message': error}), 400

    budget = Budget(status='draft', created_by=_current_user_id(),
                    total_budget=values.pop('total_budget', Decimal('0')), **values)
    db.session.add(budget)
    db.session.flush()
    for line in lines or []:
        db.session.add(BudgetLine(budget_id=budget.id, **line))
    log_audit_trail('budgets', budget.id, 'INSERT', new_values=_audit_values(budget), commit=False)
    db.session.commit()
    
    return jsonify({**_serialize_budget(budget), 'message': 'Budget created successfully'}), 201


@budgets_bp.route('/<int:budget_id>', methods=['GET'])
@check_permission('budget_read')
def get_budget(budget_id):
    budget = scope_service.require_budget_visible(db.session.get(Budget, budget_id))
    if budget is None:
        return jsonify({'message': 'Budget not found'}), 404
    body = _serialize_budget(budget)
    body['budget_lines'] = [_serialize_line(line) for line in budget.lines]
    return jsonify(body)


@budgets_bp.route('/<int:budget_id>', methods=['PUT'])
@check_permission('budget_update')
def update_budget(budget_id):
    """Edit a draft budget. budget_lines, when given, replace all lines."""
    budget = scope_service.require_budget_visible(db.session.get(Budget, budget_id))
    if budget is None:
        return jsonify({'message': 'Budget not found'}), 404
    if budget.status != 'draft':
        return jsonify({'message': f'Only draft budgets can be edited (this one is {budget.status})'}), 409
    data = request.get_json(silent=True) or {}
    values, lines, error = _validate_budget_payload(data, budget)
    if error:
        return jsonify({'message': error}), 400

    old_values = _audit_values(budget)
    for field, value in values.items():
        setattr(budget, field, value)
    if lines is not None:
        budget.lines.clear()
        db.session.flush()
        for line in lines:
            budget.lines.append(BudgetLine(**line))
    log_audit_trail('budgets', budget.id, 'UPDATE', old_values=old_values,
                    new_values=_audit_values(budget), commit=False)
    db.session.commit()
    return jsonify({**_serialize_budget(budget), 'message': 'Budget updated successfully'})


@budgets_bp.route('/<int:budget_id>', methods=['DELETE'])
@check_permission('budget_delete')
def delete_budget(budget_id):
    budget = scope_service.require_budget_visible(db.session.get(Budget, budget_id))
    if budget is None:
        return jsonify({'message': 'Budget not found'}), 404
    if budget.status != 'draft':
        return jsonify({'message': f'Only draft budgets can be deleted (this one is {budget.status})'}), 409
    log_audit_trail('budgets', budget.id, 'DELETE', old_values=_audit_values(budget), commit=False)
    db.session.delete(budget)
    db.session.commit()
    return jsonify({'message': 'Budget deleted successfully'})


@budgets_bp.route('/<int:budget_id>/submit', methods=['POST'])
@check_permission('budget_update')
def submit_budget(budget_id):
    """Send a draft for approval."""
    budget = scope_service.require_budget_visible(db.session.get(Budget, budget_id))
    if budget is None:
        return jsonify({'message': 'Budget not found'}), 404
    if budget.status != 'draft':
        return jsonify({'message': f'Only draft budgets can be submitted (this one is {budget.status})'}), 409
    if not budget.total_budget or budget.total_budget <= 0:
        return jsonify({'message': 'A budget must have a positive total before it is submitted'}), 400
    old_values = _audit_values(budget)
    budget.status = 'submitted'
    budget.submitted_by = _current_user_id()
    budget.submitted_at = datetime.utcnow()
    budget.review_notes = None
    log_audit_trail('budgets', budget.id, 'SUBMIT', old_values=old_values,
                    new_values=_audit_values(budget), commit=False)
    db.session.commit()
    return jsonify({**_serialize_budget(budget), 'message': 'Budget submitted for approval'})


def _review(budget_id, approve):
    budget = scope_service.require_budget_visible(db.session.get(Budget, budget_id))
    if budget is None:
        return jsonify({'message': 'Budget not found'}), 404
    if budget.status != 'submitted':
        return jsonify({'message': f'Only submitted budgets can be reviewed (this one is {budget.status})'}), 409
    reviewer_id = _current_user_id()
    # Segregation of duties: whoever submitted (or created) a budget cannot approve it
    if reviewer_id in (budget.submitted_by, budget.created_by):
        return jsonify({'message': 'You cannot review a budget you created or submitted'}), 403
    data = request.get_json(silent=True) or {}
    notes = str(data.get('notes') or data.get('reason') or '').strip() or None
    if not approve and not notes:
        return jsonify({'message': 'A reason is required to reject a budget'}), 400

    if approve:
        from services import approval_service
        from services.posting_service import PostingError
        try:
            approval_service.authorize('budget', budget.total_budget or 0, g.current_user, 'budgets', budget.id,
                                       org_unit_id=approval_service.document_unit([budget.project_id]),
                                       preparer_id=budget.created_by)
        except PostingError as error:
            return jsonify({'message': error.message}), error.status
    old_values = _audit_values(budget)
    if approve:
        budget.status = 'approved'
        budget.approved_by = reviewer_id
        budget.approved_at = datetime.utcnow()
    else:
        budget.status = 'draft'
    budget.review_notes = notes
    log_audit_trail('budgets', budget.id, 'APPROVE' if approve else 'REJECT', old_values=old_values,
                    new_values={**_audit_values(budget), 'notes': notes}, commit=False)
    db.session.commit()
    return jsonify({**_serialize_budget(budget),
                    'message': 'Budget approved' if approve else 'Budget returned to draft'})


@budgets_bp.route('/<int:budget_id>/approve', methods=['POST'])
@check_permission('budget_approve')
def approve_budget(budget_id):
    return _review(budget_id, approve=True)


@budgets_bp.route('/<int:budget_id>/reject', methods=['POST'])
@check_permission('budget_approve')
def reject_budget(budget_id):
    return _review(budget_id, approve=False)


@budgets_bp.route('/<int:budget_id>/lines', methods=['GET'])
@check_permission('budget_read')
def get_budget_lines(budget_id):
    """Get budget lines for a specific budget"""
    budget = scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    
    budget_lines = BudgetLine.query.filter_by(budget_id=budget_id).join(Account).all()
    
    lines_data = []
    for line in budget_lines:
        actual_expenses = budget_actual(budget, line)
        
        variance = float(line.budgeted_amount) - float(actual_expenses)
        
        lines_data.append({
            'id': line.id,
            'account_id': line.account_id,
            'account_code': line.account.code,
            'account_name': line.account.name,
            'cost_center_id': line.cost_center_id,
            'cost_center_name': line.cost_center.name if line.cost_center else None,
            'budgeted_amount': float(line.budgeted_amount),
            'actual_expenses': float(actual_expenses),
            'variance': variance,
            'variance_percentage': (variance / float(line.budgeted_amount) * 100) if line.budgeted_amount > 0 else 0,
            'period_month': line.period_month,
            'notes': line.notes
        })
    
    return jsonify({
        'budget': {
            'id': budget.id,
            'name': budget.name,
            'budget_year': budget.budget_year,
            'total_budget': float(budget.total_budget)
        },
        'budget_lines': lines_data,
        'total_lines': len(lines_data)
    })

@budgets_bp.route('/<int:budget_id>/variance-analysis', methods=['GET'])
@check_permission('budget_read')
def get_budget_variance_analysis(budget_id):
    """Get detailed variance analysis for a budget"""
    budget = scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    
    # Get all budget lines with actual vs budgeted analysis
    budget_lines = BudgetLine.query.filter_by(budget_id=budget_id).join(Account).all()
    
    variance_analysis = []
    total_budgeted = Decimal('0')
    total_actual = Decimal('0')
    
    for line in budget_lines:
        actual_expenses = budget_actual(budget, line)
        
        # Calculate variance
        variance_analysis_line = FinancialCalculationService.calculate_budget_variance(
            actual_expenses, line.budgeted_amount
        )
        
        variance_analysis_line.update({
            'account_id': line.account_id,
            'account_code': line.account.code,
            'account_name': line.account.name,
            'cost_center_name': line.cost_center.name if line.cost_center else None,
            'period_month': line.period_month
        })
        
        variance_analysis.append(variance_analysis_line)
        total_budgeted += line.budgeted_amount
        total_actual += actual_expenses
    
    # Overall budget performance
    overall_variance = FinancialCalculationService.calculate_budget_variance(
        total_actual, total_budgeted
    )
    
    return jsonify({
        'budget': {
            'id': budget.id,
            'name': budget.name,
            'budget_year': budget.budget_year,
            'period': f"{budget.start_date} to {budget.end_date}"
        },
        'overall_performance': overall_variance,
        'line_item_analysis': variance_analysis,
        'summary': {
            'total_budget_lines': len(variance_analysis),
            'favorable_variances': len([v for v in variance_analysis if v['variance_type'] == 'favorable']),
            'unfavorable_variances': len([v for v in variance_analysis if v['variance_type'] == 'unfavorable'])
        }
    })

# ============================================================================
# CONTROL (G19): availability, revisions, transfers
# ============================================================================

def _available_floor(line):
    """What a line cannot go below: what is already spent or committed."""
    from services import budget_control
    status = budget_control.availability(line)
    return Decimal(str(status['actual'])) + Decimal(str(status['committed']))


@budgets_bp.route('/<int:budget_id>/availability', methods=['GET'])
@check_permission('budget_read')
def get_budget_availability(budget_id):
    """Per line: budgeted, actual, committed (open purchase orders) and available."""
    from services import budget_control
    budget = scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    lines = []
    for line in budget.lines:
        status = budget_control.availability(line)
        lines.append({**_serialize_line(line), **status})
    totals = {key: round(sum(l[key] for l in lines), 2) for key in ('budgeted', 'actual', 'committed', 'available')}
    return jsonify({'budget_id': budget.id, 'version': budget.version, 'status': budget.status,
                    'control_mode': budget_control.control_mode(), 'lines': lines, 'totals': totals})


def _serialize_revision(revision):
    import json
    return {'id': revision.id, 'budget_id': revision.budget_id, 'version': revision.version,
            'status': revision.status, 'reason': revision.reason, 'changes': json.loads(revision.changes),
            'snapshot': json.loads(revision.snapshot) if revision.snapshot else None,
            'created_by': revision.created_by, 'created_at': revision.created_at.isoformat(),
            'reviewed_by': revision.reviewed_by,
            'reviewed_at': revision.reviewed_at.isoformat() if revision.reviewed_at else None,
            'review_notes': revision.review_notes}


@budgets_bp.route('/<int:budget_id>/revisions', methods=['GET'])
@check_permission('budget_read')
def list_budget_revisions(budget_id):
    scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    revisions = BudgetRevision.query.filter_by(budget_id=budget_id).order_by(BudgetRevision.id.desc()).all()
    transfers = BudgetTransfer.query.filter_by(budget_id=budget_id).order_by(BudgetTransfer.id.desc()).all()
    return jsonify({
        'revisions': [_serialize_revision(r) for r in revisions],
        'transfers': [{'id': t.id, 'from_line_id': t.from_line_id, 'to_line_id': t.to_line_id,
                       'amount': float(t.amount), 'reason': t.reason, 'created_by': t.created_by,
                       'created_at': t.created_at.isoformat()} for t in transfers],
    })


@budgets_bp.route('/<int:budget_id>/revisions', methods=['POST'])
@check_permission('budget_update')
def propose_budget_revision(budget_id):
    """Propose new amounts for an approved budget.

    Body: {reason, lines: [{line_id, budgeted_amount} | {account_id, cost_center_id?, budgeted_amount}]}
    Another user with budget_approve applies it.
    """
    import json
    budget = scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    if budget.status != 'approved':
        return jsonify({'message': 'Only approved budgets are revised; edit a draft directly'}), 409
    if BudgetRevision.query.filter_by(budget_id=budget.id, status='submitted').first():
        return jsonify({'message': 'A revision of this budget is already waiting for review'}), 409
    data = request.get_json(silent=True) or {}
    reason = str(data.get('reason') or '').strip()
    if not reason:
        return jsonify({'message': 'A reason is required'}), 400
    changes = []
    current = {line.id: line for line in budget.lines}
    for index, item in enumerate(data.get('lines') or [], start=1):
        amount, error = _parse_amount(item.get('budgeted_amount'), f'Line {index}: budgeted_amount')
        if error:
            return jsonify({'message': error}), 400
        if item.get('line_id'):
            if int(item['line_id']) not in current:
                return jsonify({'message': f'Line {index}: budget line not in this budget'}), 400
            changes.append({'line_id': int(item['line_id']), 'budgeted_amount': str(amount)})
        else:
            account = db.session.get(Account, item.get('account_id') or 0)
            if account is None:
                return jsonify({'message': f'Line {index}: account not found'}), 400
            if item.get('cost_center_id') and not db.session.get(CostCenter, item['cost_center_id']):
                return jsonify({'message': f'Line {index}: cost center not found'}), 400
            changes.append({'account_id': account.id, 'cost_center_id': item.get('cost_center_id') or None,
                            'budgeted_amount': str(amount)})
    if not changes:
        return jsonify({'message': 'A revision needs at least one line change'}), 400
    revision = BudgetRevision(budget_id=budget.id, version=budget.version + 1, status='submitted',
                              reason=reason, changes=json.dumps(changes), created_by=_current_user_id())
    db.session.add(revision)
    db.session.flush()
    log_audit_trail('budget_revisions', revision.id, 'INSERT', new_values={'budget_id': budget.id,
                    'version': revision.version, 'changes': changes}, commit=False)
    db.session.commit()
    return jsonify(_serialize_revision(revision)), 201


@budgets_bp.route('/revisions/<int:revision_id>/<action>', methods=['POST'])
@check_permission('budget_approve')
def review_budget_revision(revision_id, action):
    """approve: apply the revision (version + 1); reject: with a reason."""
    import json
    if action not in ('approve', 'reject'):
        return jsonify({'message': 'Unknown action'}), 404
    revision = BudgetRevision.query.get_or_404(revision_id)
    if revision.status != 'submitted':
        return jsonify({'message': f'This revision is {revision.status}'}), 409
    if revision.created_by == _current_user_id():
        return jsonify({'message': 'You proposed this revision; another user must review it'}), 403
    data = request.get_json(silent=True) or {}
    notes = str(data.get('notes') or data.get('reason') or '').strip() or None
    budget = revision.budget_id and db.session.get(Budget, revision.budget_id)
    if action == 'reject':
        if not notes:
            return jsonify({'message': 'A reason is required to reject a revision'}), 400
        revision.status = 'rejected'
    else:
        current = {line.id: line for line in budget.lines}
        snapshot = [{'line_id': l.id, 'account_id': l.account_id, 'budgeted_amount': str(l.budgeted_amount)}
                    for l in budget.lines]
        for change in json.loads(revision.changes):
            amount = Decimal(change['budgeted_amount'])
            if 'line_id' in change:
                line = current[change['line_id']]
                floor = _available_floor(line)
                if amount < floor:
                    db.session.rollback()
                    return jsonify({'message': f'Line {line.id} cannot go below what is spent or committed '
                                               f'({float(floor):,.2f})'}), 409
                line.budgeted_amount = amount
            else:
                budget.lines.append(BudgetLine(account_id=change['account_id'],
                                               cost_center_id=change.get('cost_center_id'),
                                               budgeted_amount=amount))
        db.session.flush()
        budget.total_budget = sum((Decimal(str(l.budgeted_amount)) for l in budget.lines), Decimal('0'))
        budget.version = revision.version
        revision.snapshot = json.dumps(snapshot)
        revision.status = 'approved'
    revision.reviewed_by = _current_user_id()
    revision.reviewed_at = datetime.utcnow()
    revision.review_notes = notes
    log_audit_trail('budget_revisions', revision.id, action.upper(), new_values={
        'budget_id': revision.budget_id, 'version': revision.version, 'notes': notes}, commit=False)
    db.session.commit()
    return jsonify({**_serialize_revision(revision), 'budget': _serialize_budget(budget)})


@budgets_bp.route('/<int:budget_id>/transfers', methods=['POST'])
@check_permission('budget_approve')
def transfer_between_lines(budget_id):
    """Move budget from one line to another of an approved budget (total unchanged).

    Body: {from_line_id, to_line_id, amount, reason}. The source line cannot go
    below what is already spent or committed.
    """
    budget = scope_service.require_budget_visible(Budget.query.get_or_404(budget_id))
    if budget.status != 'approved':
        return jsonify({'message': 'Transfers apply to approved budgets'}), 409
    data = request.get_json(silent=True) or {}
    lines = {line.id: line for line in budget.lines}
    try:
        source, target = lines[int(data.get('from_line_id'))], lines[int(data.get('to_line_id'))]
    except (KeyError, TypeError, ValueError):
        return jsonify({'message': 'from_line_id and to_line_id must be lines of this budget'}), 400
    if source.id == target.id:
        return jsonify({'message': 'Choose two different lines'}), 400
    amount, error = _parse_amount(data.get('amount'), 'amount')
    if error or amount == 0:
        return jsonify({'message': error or 'amount must be positive'}), 400
    reason = str(data.get('reason') or '').strip()
    if not reason:
        return jsonify({'message': 'A reason is required'}), 400
    floor = _available_floor(source)
    if Decimal(str(source.budgeted_amount)) - amount < floor:
        return jsonify({'message': f'Only {float(Decimal(str(source.budgeted_amount)) - floor):,.2f} '
                                   'of the source line is free to transfer'}), 409
    source.budgeted_amount = Decimal(str(source.budgeted_amount)) - amount
    target.budgeted_amount = Decimal(str(target.budgeted_amount)) + amount
    transfer = BudgetTransfer(budget_id=budget.id, from_line_id=source.id, to_line_id=target.id, amount=amount,
                              reason=reason, created_by=_current_user_id())
    db.session.add(transfer)
    budget.version += 1
    db.session.flush()
    log_audit_trail('budget_transfers', transfer.id, 'INSERT', new_values={
        'budget_id': budget.id, 'from': source.id, 'to': target.id, 'amount': str(amount), 'reason': reason},
        commit=False)
    db.session.commit()
    return jsonify({'id': transfer.id, 'budget': _serialize_budget(budget),
                    'lines': [_serialize_line(source), _serialize_line(target)]}), 201
