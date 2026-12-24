# backend/services/actuals_service.py
"""The one definition of "actual expenditure" (G15).

    actual = SUM((debit - credit) * entry exchange rate)
             over lines of POSTED journal entries
             on EXPENSE accounts
             dated within the period (inclusive)

* Only expense accounts count: paying cash or buying an asset is not spending
  against a budget until it is expensed.
* Credits reduce the actual: refunds, reclassifications and reversal entries
  cancel the original expense.
* Amounts are converted to the base currency with the entry's exchange rate
  (1 for base-currency entries).

Projects, budgets, grants, reports and analytics all use these functions, so
the same scope and period give the same number everywhere.

Known limitation until line-level grant tagging exists (G14): a grant's actual
is the actual of its project within the grant period, so two grants on one
project see the same spending.
"""
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, func

from models import db, Account, AccountType, JournalEntry, JournalEntryLine

CENT = Decimal('0.01')


def to_money(value):
    """Decimal rounded to cents (None -> 0)."""
    if value is None:
        return Decimal('0.00')
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def base_amount_expression():
    """Signed line amount (debit positive) in base currency."""
    return (JournalEntryLine.debit_amount - JournalEntryLine.credit_amount) * \
        func.coalesce(JournalEntry.exchange_rate, 1)


def _filtered(query, project_id=None, project_ids=None, cost_center_id=None, account_id=None,
              account_ids=None, start_date=None, end_date=None):
    query = query.select_from(JournalEntryLine).join(
        JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).join(
        Account, JournalEntryLine.account_id == Account.id
    ).filter(
        JournalEntry.is_posted.is_(True),
        Account.account_type == AccountType.EXPENSE,
    )
    if project_id is not None:
        query = query.filter(JournalEntryLine.project_id == project_id)
    if project_ids is not None:
        query = query.filter(JournalEntryLine.project_id.in_(list(project_ids) or [-1]))
    if cost_center_id is not None:
        query = query.filter(JournalEntryLine.cost_center_id == cost_center_id)
    if account_id is not None:
        query = query.filter(JournalEntryLine.account_id == account_id)
    if account_ids is not None:
        query = query.filter(JournalEntryLine.account_id.in_(list(account_ids) or [-1]))
    if start_date is not None:
        query = query.filter(JournalEntry.entry_date >= start_date)
    if end_date is not None:
        query = query.filter(JournalEntry.entry_date <= end_date)
    return query


def actual_expenses(**filters):
    """Total actual (Decimal) for the given scope.

    filters: project_id, project_ids, cost_center_id, account_id, account_ids,
    start_date, end_date. Omitted filters do not restrict.
    """
    total = _filtered(db.session.query(func.sum(base_amount_expression())), **filters).scalar()
    return to_money(total)


def actual_expenses_by(*group_columns, **filters):
    """Rows grouped by the given columns, each with .actual (Decimal) and
    .line_count. Example: actual_expenses_by(JournalEntryLine.project_id, project_ids=ids)."""
    query = db.session.query(
        *group_columns,
        func.sum(base_amount_expression()).label('actual'),
        func.count(JournalEntryLine.id).label('line_count'),
    )
    rows = _filtered(query, **filters).group_by(*group_columns).all()
    return [_Row(row, len(group_columns)) for row in rows]


def actual_expenses_map(group_column, **filters):
    """{group value: actual} for one grouping column."""
    return {row.keys[0]: row.actual for row in actual_expenses_by(group_column, **filters)}


def monthly_actuals(**filters):
    """[(year, month, actual)] in date order."""
    year = func.extract('year', JournalEntry.entry_date)
    month = func.extract('month', JournalEntry.entry_date)
    rows = _filtered(
        db.session.query(year.label('year'), month.label('month'),
                         func.sum(base_amount_expression()).label('actual')),
        **filters,
    ).group_by(year, month).order_by(year, month).all()
    return [(int(row.year), int(row.month), to_money(row.actual)) for row in rows]


class _Row:
    def __init__(self, row, key_count):
        self.keys = tuple(row[:key_count])
        self.actual = to_money(row.actual)
        self.line_count = int(row.line_count or 0)

    def __getitem__(self, index):
        return self.keys[index]


# Scopes used across the modules

def grant_scope(grant):
    """Filters for a grant's actual, or None if it cannot have one (no project)."""
    if not grant.project_id:
        return None
    return {'project_id': grant.project_id, 'start_date': grant.start_date, 'end_date': grant.end_date}


def grant_actual(grant):
    scope = grant_scope(grant)
    return actual_expenses(**scope) if scope else to_money(0)


def budget_scope(budget, line=None):
    """Filters for a budget (or one of its lines): its period, its project if it
    has one, and for a line its account and cost center."""
    scope = {'start_date': budget.start_date, 'end_date': budget.end_date}
    if budget.project_id:
        scope['project_id'] = budget.project_id
    if line is not None:
        scope['account_id'] = line.account_id
        if line.cost_center_id:
            scope['cost_center_id'] = line.cost_center_id
    return scope


def budget_actual(budget, line=None):
    return actual_expenses(**budget_scope(budget, line))


def project_actual(project, start_date=None, end_date=None):
    return actual_expenses(project_id=project.id, start_date=start_date, end_date=end_date)
