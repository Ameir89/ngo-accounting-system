# backend/api/reports/programme.py
"""Grant utilization and project financial summary."""
from flask import request, jsonify
from sqlalchemy import func
from datetime import datetime, date
from decimal import Decimal
from models import db, JournalEntryLine, Grant, GrantStatus, Project
from utils.decorators import check_permission
from services import scope_service
from services.actuals_service import actual_expenses_map, grant_actuals
from sqlalchemy.orm import selectinload
from .blueprint import reports_bp, validator


def _grant_utilization(grant, total_expenses):
    utilization_percentage = (total_expenses / grant.amount * 100) if grant.amount > 0 else 0
    remaining_balance = grant.amount - total_expenses
    return {
        'grant_amount': float(grant.amount),
        'utilized_amount': float(total_expenses),
        'remaining_balance': float(remaining_balance),
        'utilization_percentage': float(utilization_percentage),
        'status': 'over_budget' if remaining_balance < 0 else 'on_track',
    }


@reports_bp.route('/grant-utilization', methods=['GET'])
@check_permission('reports_read')
@scope_service.organization_wide
def grant_utilization_report():
    """Comprehensive grant utilization report"""
    # Get all active grants
    grants = Grant.query.options(selectinload(Grant.donor), selectinload(Grant.project)).filter_by(status=GrantStatus.ACTIVE).all()
    
    grant_utilization_data = []
    total_grants_amount = Decimal('0')
    total_utilized_amount = Decimal('0')
    
    actuals = grant_actuals(grants)  # every grant in a fixed number of queries (G30)
    for grant in grants:
        # Same figures as FinancialCalculationService.calculate_grant_utilization
        utilization = _grant_utilization(grant, actuals[grant.id])
        
        if utilization:
            grant_data = {
                'grant_id': grant.id,
                'grant_number': grant.grant_number,
                'title': grant.title,
                'donor': {
                    'id': grant.donor.id,
                    'name': grant.donor.name
                },
                'project': {
                    'id': grant.project.id if grant.project else None,
                    'name': grant.project.name if grant.project else None
                },
                'timeline': {
                    'start_date': grant.start_date.isoformat(),
                    'end_date': grant.end_date.isoformat(),
                    'days_remaining': (grant.end_date - date.today()).days
                },
                'financial': utilization,
                'performance_status': 'on_track' if utilization['utilization_percentage'] <= 100 else 'over_budget'
            }
            
            grant_utilization_data.append(grant_data)
            total_grants_amount += grant.amount
            total_utilized_amount += Decimal(str(utilization['utilized_amount']))
    
    # Overall statistics
    overall_utilization_rate = (total_utilized_amount / total_grants_amount * 100) if total_grants_amount > 0 else 0
    grants_over_budget = len([g for g in grant_utilization_data if g['performance_status'] == 'over_budget'])
    
    return jsonify({
        'report_info': {
            'report_name': 'Grant Utilization Report',
            'generated_at': datetime.utcnow().isoformat(),
            'total_grants': len(grant_utilization_data)
        },
        'summary': {
            'total_grant_amount': float(total_grants_amount),
            'total_utilized_amount': float(total_utilized_amount),
            'overall_utilization_rate': float(overall_utilization_rate),
            'grants_over_budget': grants_over_budget,
            'remaining_budget': float(total_grants_amount - total_utilized_amount)
        },
        'grants': grant_utilization_data
    })

@reports_bp.route('/project-financial-summary', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    start_date={'type': str},
    end_date={'type': str},
    project_id={'type': int}
)
@scope_service.organization_wide
def project_financial_summary():
    """Financial summary report by project"""
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    project_id = request.args.get('project_id', type=int)
    
    # Parse dates
    start_date = None
    end_date = None
    if start_date_str:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
    if end_date_str:
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    
    # Build base query
    query = Project.query.filter_by(is_active=True)
    if project_id:
        query = query.filter_by(id=project_id)
    
    projects = query.options(selectinload(Project.cost_center)).all()
    project_ids = [p.id for p in projects]
    
    # One grouped query each for actuals and grant funding (no query per project)
    actuals = actual_expenses_map(JournalEntryLine.project_id, project_ids=project_ids,
                                  start_date=start_date, end_date=end_date) if project_ids else {}
    grant_totals = dict(db.session.query(Grant.project_id, func.sum(Grant.amount))
                        .filter(Grant.project_id.in_(project_ids))
                        .group_by(Grant.project_id).all()) if project_ids else {}
    
    project_summaries = []
    
    for project in projects:
        # Actual expenditure (services/actuals_service.py)
        total_expenses = actuals.get(project.id, Decimal('0'))
        total_grant_amount = grant_totals.get(project.id) or Decimal('0')
        
        # Calculate budget variance
        budget_variance = float(project.budget_amount or 0) - float(total_expenses)
        budget_utilization = (float(total_expenses) / float(project.budget_amount) * 100) if project.budget_amount else 0
        
        project_summary = {
            'project': {
                'id': project.id,
                'code': project.code,
                'name': project.name,
                'description': project.description,
                'cost_center': project.cost_center.name if project.cost_center else None
            },
            'financial': {
                'budget_amount': float(project.budget_amount or 0),
                'total_expenses': float(total_expenses),
                'budget_variance': budget_variance,
                'budget_utilization_percentage': budget_utilization,
                'total_grant_funding': float(total_grant_amount)
            },
            'performance': {
                'status': 'over_budget' if budget_utilization > 100 else 'within_budget',
                'variance_percentage': (budget_variance / float(project.budget_amount) * 100) if project.budget_amount else 0
            }
        }
        
        project_summaries.append(project_summary)
    
    return jsonify({
        'report_info': {
            'report_name': 'Project Financial Summary',
            'period': f"{start_date_str or 'All'} to {end_date_str or 'All'}",
            'generated_at': datetime.utcnow().isoformat()
        },
        'projects': project_summaries,
        'total_projects': len(project_summaries)
    })
