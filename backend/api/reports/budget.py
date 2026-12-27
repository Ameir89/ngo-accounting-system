# backend/api/reports/budget.py
"""Budget against actuals."""
from flask import request, jsonify
from datetime import datetime
from decimal import Decimal
from models import Budget, BudgetLine
from utils.decorators import check_permission
from services import scope_service
from services.actuals_service import budget_actual
from sqlalchemy.orm import selectinload
from .blueprint import reports_bp, validator


@reports_bp.route('/budget-comparison', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    budget_id={'type': int},
    period={'type': str, 'choices': ['monthly', 'quarterly', 'annual']}
)
@scope_service.organization_wide
def budget_comparison_report():
    """Budget vs actual comparison report"""
    budget_id = request.args.get('budget_id', type=int)
    period = request.args.get('period', 'monthly')
    
    if budget_id:
        budgets = [Budget.query.get_or_404(budget_id)]
    else:
        budgets = Budget.query.filter_by(is_active=True).all()
    
    comparison_data = []
    
    for budget in budgets:
        # Get budget lines
        budget_lines = BudgetLine.query.options(selectinload(BudgetLine.account), selectinload(BudgetLine.cost_center)).filter_by(budget_id=budget.id).all()
        
        budget_comparison = {
            'budget': {
                'id': budget.id,
                'name': budget.name,
                'budget_year': budget.budget_year,
                'project_name': budget.project.name if budget.project else None,
                'period': f"{budget.start_date.isoformat()} to {budget.end_date.isoformat()}",
                'total_budget': float(budget.total_budget)
            },
            'line_comparisons': [],
            'summary': {
                'total_budgeted': float(budget.total_budget),
                'total_actual': 0,
                'total_variance': 0,
                'variance_percentage': 0
            }
        }
        
        total_actual = Decimal('0')
        
        for line in budget_lines:
            actual_amount = budget_actual(budget, line)
            
            variance = float(line.budgeted_amount) - float(actual_amount)
            variance_percentage = (variance / float(line.budgeted_amount) * 100) if line.budgeted_amount > 0 else 0
            
            line_comparison = {
                'account': {
                    'id': line.account.id,
                    'code': line.account.code,
                    'name': line.account.name
                },
                'budgeted_amount': float(line.budgeted_amount),
                'actual_amount': float(actual_amount),
                'variance': variance,
                'variance_percentage': variance_percentage,
                'variance_type': 'favorable' if variance > 0 else 'unfavorable',
                'period_month': line.period_month
            }
            
            budget_comparison['line_comparisons'].append(line_comparison)
            total_actual += actual_amount
        
        # Update summary
        total_variance = float(budget.total_budget) - float(total_actual)
        budget_comparison['summary'].update({
            'total_actual': float(total_actual),
            'total_variance': total_variance,
            'variance_percentage': (total_variance / float(budget.total_budget) * 100) if budget.total_budget > 0 else 0
        })
        
        comparison_data.append(budget_comparison)
    
    return jsonify({
        'report_info': {
            'report_name': 'Budget vs Actual Comparison',
            'period_type': period,
            'generated_at': datetime.utcnow().isoformat()
        },
        'comparisons': comparison_data,
        'total_budgets': len(comparison_data)
    })
