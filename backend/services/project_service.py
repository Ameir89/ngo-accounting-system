# backend/services/project_service.py
"""Project management and MEL (G23).

Progress report, per activity:
    financial  planned budget vs actual (journal lines tagged with the activity)
    physical   progress % reported for the activity
    schedule   share of the planned duration elapsed
Overall physical progress is the average of the activities weighted by their
planned budget (equal weights when no activity has a budget).

Indicator achievement = (latest value - baseline) / (target - baseline),
so it works for indicators that should go down as well as up.

Closure: a project closes only when every grant on it is closed out, no
entry tagged with it is waiting for review and no purchase document or
advance for it is still open. A closed project takes no postings
(grant_service.check_entry).
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func

from models import (db, Account, Grant, Indicator, JournalEntryLine, ProjectActivity, ProjectMilestone,
                    PurchaseOrder, StaffAdvance)
from services import grant_service
from services import posting_service as posting
from services.actuals_service import actual_expenses_by, actual_expenses_map, grant_actual, project_actual
from services.audit_service import log_audit_trail
from services.posting_service import PostingError

PROJECT_STATUSES = ('planning', 'active', 'on_hold', 'closed')
ACTIVITY_STATUSES = ('planned', 'in_progress', 'completed', 'cancelled')
OPEN_PO_STATUSES = ('pending', 'approved', 'ordered', 'partially_received')


def _pct(part, whole):
    return float(Decimal(str(part)) / Decimal(str(whole)) * 100) if whole else 0.0


def schedule_elapsed(start, end, today=None):
    today = today or date.today()
    if not start or not end or end <= start:
        return None
    if today <= start:
        return 0.0
    if today >= end:
        return 100.0
    return round((today - start).days / (end - start).days * 100, 2)


def indicator_status(indicator):
    latest = indicator.measurements[-1] if indicator.measurements else None
    baseline = Decimal(str(indicator.baseline_value or 0))
    target = Decimal(str(indicator.target_value))
    achievement = None
    if latest is not None and target != baseline:
        achievement = round(float((Decimal(str(latest.value)) - baseline) / (target - baseline) * 100), 2)
    return {
        'id': indicator.id, 'code': indicator.code, 'name': indicator.name, 'unit': indicator.unit,
        'logframe_item_id': indicator.logframe_item_id,
        'baseline_value': float(baseline), 'target_value': float(target),
        'baseline_date': indicator.baseline_date.isoformat() if indicator.baseline_date else None,
        'target_date': indicator.target_date.isoformat() if indicator.target_date else None,
        'means_of_verification': indicator.means_of_verification, 'frequency': indicator.frequency,
        'is_active': indicator.is_active,
        'latest_value': float(latest.value) if latest else None,
        'latest_date': latest.measured_on.isoformat() if latest else None,
        'achievement_pct': achievement,
        'measurements': [{'id': m.id, 'measured_on': m.measured_on.isoformat(), 'value': float(m.value),
                          'notes': m.notes, 'recorded_by': m.recorded_by} for m in indicator.measurements],
    }


def progress(project, today=None):
    today = today or date.today()
    activities = ProjectActivity.query.filter_by(project_id=project.id).order_by(ProjectActivity.code).all()
    actual_by_activity = actual_expenses_map(JournalEntryLine.activity_id, project_id=project.id)
    rows = []
    total_planned, total_actual, weighted = Decimal('0'), Decimal('0'), Decimal('0')
    counted = [a for a in activities if a.status != 'cancelled']
    for activity in activities:
        planned = posting.money(activity.planned_budget)
        actual = actual_by_activity.get(activity.id, Decimal('0.00'))
        elapsed = schedule_elapsed(activity.start_date, activity.end_date, today)
        physical = float(activity.progress_pct or 0)
        burn = _pct(actual, planned) if planned else None
        flags = []
        if planned and actual > planned:
            flags.append('over_budget')
        if elapsed is not None and activity.status not in ('completed', 'cancelled') and physical + 10 < elapsed:
            flags.append('behind_schedule')
        if burn is not None and burn > physical + 20:
            flags.append('spending_ahead_of_progress')
        rows.append({
            'id': activity.id, 'code': activity.code, 'name': activity.name, 'status': activity.status,
            'start_date': activity.start_date.isoformat() if activity.start_date else None,
            'end_date': activity.end_date.isoformat() if activity.end_date else None,
            'responsible_user_id': activity.responsible_user_id,
            'planned_budget': float(planned), 'actual': float(actual),
            'remaining': float(planned - actual), 'budget_burn_pct': burn,
            'physical_progress_pct': physical, 'schedule_elapsed_pct': elapsed, 'flags': flags,
        })
        if activity.status != 'cancelled':
            total_planned += planned
            total_actual += actual
            weighted += planned * Decimal(str(physical))
    if total_planned > 0:
        overall_physical = float(weighted / total_planned)
    elif counted:
        overall_physical = sum(float(a.progress_pct or 0) for a in counted) / len(counted)
    else:
        overall_physical = 0.0
    project_total = project_actual(project)
    milestones = ProjectMilestone.query.filter_by(project_id=project.id).order_by(ProjectMilestone.due_date).all()
    indicators = Indicator.query.filter_by(project_id=project.id).order_by(Indicator.code).all()
    return {
        'project': {'id': project.id, 'code': project.code, 'name': project.name, 'status': project.status,
                    'start_date': project.start_date.isoformat() if project.start_date else None,
                    'end_date': project.end_date.isoformat() if project.end_date else None,
                    'budget_amount': float(project.budget_amount or 0)},
        'as_of': today.isoformat(),
        'summary': {
            'planned_budget': float(total_planned),
            'actual_on_activities': float(total_actual),
            'actual_not_on_activities': float(project_total - total_actual),
            'actual_total': float(project_total),
            'financial_progress_pct': _pct(total_actual, total_planned) if total_planned else None,
            'physical_progress_pct': round(overall_physical, 2),
            'schedule_elapsed_pct': schedule_elapsed(project.start_date, project.end_date, today),
            'milestones_achieved': sum(1 for m in milestones if m.status == 'achieved'),
            'milestones_total': sum(1 for m in milestones if m.status != 'cancelled'),
            'milestones_overdue': sum(1 for m in milestones if m.status == 'pending' and m.due_date < today),
        },
        'activities': rows,
        'milestones': [serialize_milestone(m, today) for m in milestones],
        'indicators': [indicator_status(i) for i in indicators],
    }


def serialize_milestone(m, today=None):
    today = today or date.today()
    return {'id': m.id, 'project_id': m.project_id, 'activity_id': m.activity_id, 'name': m.name,
            'due_date': m.due_date.isoformat(), 'status': m.status,
            'achieved_date': m.achieved_date.isoformat() if m.achieved_date else None, 'notes': m.notes,
            'overdue': m.status == 'pending' and m.due_date < today}


def funding(project):
    """Funding sources of the project: each grant (co-funding) and the
    organization's own funds (spending not tagged with a grant)."""
    by_grant = actual_expenses_map(JournalEntryLine.grant_id, project_id=project.id)
    total = sum(by_grant.values(), Decimal('0'))
    grants = Grant.query.filter_by(project_id=project.id).order_by(Grant.start_date).all()
    if len(grants) == 1 and None in by_grant:
        # Same rule as actuals_service: untagged spending of a single-grant
        # project counts against that grant
        by_grant[grants[0].id] = by_grant.get(grants[0].id, Decimal('0')) + by_grant.pop(None)
    rows = []
    for grant in grants:
        tagged = by_grant.get(grant.id, Decimal('0'))
        rows.append({
            'grant_id': grant.id, 'grant_number': grant.grant_number, 'donor': grant.donor.name,
            'currency': grant.currency.code, 'amount': float(grant.amount),
            'received': float(grant_service.received_total(grant)),
            'spent_base': float(tagged), 'share_of_spending_pct': _pct(tagged, total) if total else 0.0,
            'cost_share_required': float(grant.cost_share_amount or 0),
            'closed': grant_service.is_closed(grant),
        })
    own = by_grant.get(None, Decimal('0'))
    return {
        'project_id': project.id, 'base_currency': posting.base_currency_code(),
        'total_spent_base': float(total), 'grants': rows,
        'own_funds_spent_base': float(own),
        'own_funds_share_pct': _pct(own, total) if total else 0.0,
        'cost_share_required': float(sum((Decimal(str(g.cost_share_amount or 0)) for g in grants), Decimal('0'))),
    }


def closure_blockers(project):
    blockers = []
    open_grants = [g.grant_number for g in Grant.query.filter_by(project_id=project.id).all()
                   if not grant_service.is_closed(g)]
    if open_grants:
        blockers.append(f'grants not closed out: {", ".join(open_grants)}')
    pending = grant_service.pending_entry_count(project_id=project.id)
    if pending:
        blockers.append(f'{pending} unposted journal entries tagged with the project')
    pos = PurchaseOrder.query.filter(PurchaseOrder.project_id == project.id,
                                     PurchaseOrder.status.in_(OPEN_PO_STATUSES)).count()
    if pos:
        blockers.append(f'{pos} open purchase orders')
    advances = StaffAdvance.query.filter(StaffAdvance.project_id == project.id,
                                         StaffAdvance.status.in_(('draft', 'issued'))).count()
    if advances:
        blockers.append(f'{advances} open staff advances')
    try:
        from models import PurchaseRequisition
        prs = PurchaseRequisition.query.filter(PurchaseRequisition.project_id == project.id,
                                               PurchaseRequisition.status.in_(('draft', 'submitted', 'approved'))).count()
        if prs:
            blockers.append(f'{prs} open purchase requisitions')
    except ImportError:
        pass
    return blockers


def close(project, user, notes=None):
    if project.status == 'closed':
        raise PostingError(f'Project {project.code} is already closed', 409)
    blockers = closure_blockers(project)
    if blockers:
        raise PostingError('The project cannot be closed: ' + '; '.join(blockers), 409)
    old = project.status
    project.status = 'closed'
    project.is_active = False
    project.closed_at = datetime.utcnow()
    project.closed_by = user.id
    project.closure_notes = notes
    for activity in ProjectActivity.query.filter_by(project_id=project.id).all():
        if activity.status in ('planned', 'in_progress'):
            activity.status = 'cancelled' if activity.status == 'planned' else 'completed'
    log_audit_trail('projects', project.id, 'CLOSE', old_values={'status': old},
                    new_values={'status': 'closed', 'notes': notes}, user_id=user.id, commit=False)


def reopen(project, user, reason):
    if project.status != 'closed':
        raise PostingError('Only a closed project can be reopened', 409)
    if not reason:
        raise PostingError('A reason is required to reopen a project')
    project.status = 'active'
    project.is_active = True
    project.closure_notes = f'Reopened: {reason}'
    project.closed_at = None
    project.closed_by = None
    log_audit_trail('projects', project.id, 'REOPEN', new_values={'reason': reason}, user_id=user.id, commit=False)


def final_report(project):
    expenses = actual_expenses_by(JournalEntryLine.account_id, Account.code, Account.name, project_id=project.id)
    report = progress(project)
    report['closure'] = {
        'status': project.status,
        'closed_at': project.closed_at.isoformat() if project.closed_at else None,
        'closed_by': project.closed_by, 'notes': project.closure_notes,
        'blockers': closure_blockers(project) if project.status != 'closed' else [],
    }
    report['funding'] = funding(project)
    report['expenses_by_account'] = [{'account_id': r[0], 'code': r[1], 'name': r[2], 'amount': float(r.actual)}
                                     for r in sorted(expenses, key=lambda r: r[1])]
    report['grants'] = [{'grant_number': g.grant_number, 'spent_base': float(grant_actual(g)),
                         'closed': grant_service.is_closed(g), 'treatment': g.closeout_treatment}
                        for g in Grant.query.filter_by(project_id=project.id).all()]
    return report
