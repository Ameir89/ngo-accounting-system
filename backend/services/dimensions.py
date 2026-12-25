# backend/services/dimensions.py
"""Validation of the reporting dimensions of a line (G14).

Journal lines, supplier invoice lines, voucher lines and purchase order
lines may carry a grant, a project activity and a budget line. The rules:

* grant: must exist; a grant tied to a project fixes the line's project
  (filled in when missing, an error when different); an expense dated
  outside the grant period is not eligible.
* activity: must be active and belong to the line's project (fills it in).
* budget line: its budget must be approved, the account must be the budget
  line's account, the date must be in the budget period and the project must
  match the budget's project.
"""
from models import db, BudgetLine, Grant, ProjectActivity, AccountType

DIMENSIONS = ('grant_id', 'activity_id', 'budget_line_id')


class DimensionError(ValueError):
    pass


def resolve(account, on_date, project_id=None, grant_id=None, activity_id=None, budget_line_id=None):
    """Return {'project_id', 'grant_id', 'activity_id', 'budget_line_id'} or raise DimensionError."""
    if grant_id is not None:
        grant = db.session.get(Grant, grant_id)
        if grant is None:
            raise DimensionError(f'grant {grant_id} not found')
        if grant.project_id:
            if project_id is None:
                project_id = grant.project_id
            elif project_id != grant.project_id:
                raise DimensionError(f'grant {grant.grant_number} belongs to another project')
        if account is not None and account.account_type == AccountType.EXPENSE and on_date is not None \
                and not (grant.start_date <= on_date <= grant.end_date):
            raise DimensionError(f'{on_date.isoformat()} is outside the period of grant {grant.grant_number}')

    if activity_id is not None:
        activity = db.session.get(ProjectActivity, activity_id)
        if activity is None or not activity.is_active:
            raise DimensionError(f'activity {activity_id} not found or inactive')
        if project_id is None:
            project_id = activity.project_id
        elif activity.project_id != project_id:
            raise DimensionError(f'activity {activity.code} belongs to another project')

    if budget_line_id is not None:
        line = db.session.get(BudgetLine, budget_line_id)
        if line is None:
            raise DimensionError(f'budget line {budget_line_id} not found')
        budget = line.budget
        if budget.status != 'approved':
            raise DimensionError(f'budget {budget.name} is not approved')
        if account is not None and line.account_id != account.id:
            raise DimensionError(f'budget line {budget_line_id} is for another account')
        if on_date is not None and not (budget.start_date <= on_date <= budget.end_date):
            raise DimensionError(f'{on_date.isoformat()} is outside the period of budget {budget.name}')
        if budget.project_id:
            if project_id is None:
                project_id = budget.project_id
            elif project_id != budget.project_id:
                raise DimensionError(f'budget {budget.name} belongs to another project')

    return {'project_id': project_id, 'grant_id': grant_id, 'activity_id': activity_id,
            'budget_line_id': budget_line_id}
