# backend/services/actuals_service.py
"""The one definition of "actual expenditure" (G15).

    actual = SUM(base_debit - base_credit)
             over lines of POSTED journal entries (year-end closing excluded)
             on EXPENSE accounts
             dated within the period (inclusive)

* Only expense accounts count: paying cash or buying an asset is not spending
  against a budget until it is expensed.
* Credits reduce the actual: refunds, reclassifications and reversal entries
  cancel the original expense.
* Amounts are the base-currency amounts stored on each line (G16).

Projects, budgets, grants, reports and analytics all use these functions, so
the same scope and period give the same number everywhere.

Grants and budget lines (G14): lines tagged with grant_id / budget_line_id
belong to that grant / budget line. Untagged lines fall back to the older
rule (a grant's project within the grant period while the project has a
single grant; a budget line's account, cost center and project).
"""
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, func, or_

from models import db, Account, AccountType, Grant, JournalEntry, JournalEntryLine

CENT = Decimal('0.01')


def to_money(value):
    """Decimal rounded to cents (None -> 0)."""
    if value is None:
        return Decimal('0.00')
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def base_amount_expression():
    """Signed line amount (debit positive) in base currency."""
    return JournalEntryLine.base_debit - JournalEntryLine.base_credit


def _filtered(query, project_id=None, project_ids=None, cost_center_id=None, account_id=None,
              account_ids=None, start_date=None, end_date=None, grant=None, budget_line_ids=None,
              grant_id=None):
    """Apply the actual-expenditure definition and a scope to `query`.

    grant: lines tagged with the grant (G14); untagged lines of the grant's
        project count too while the project has no other grant, so books kept
        before line tagging still report.
    budget_line_ids: lines tagged with one of these budget lines, plus untagged
        lines that match the other filters (project/account/cost center).
    """
    query = query.select_from(JournalEntryLine).join(
        JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).join(
        Account, JournalEntryLine.account_id == Account.id
    ).filter(
        JournalEntry.is_posted.is_(True),
        # The year-end closing entry moves expenses to net assets; it is not spending
        JournalEntry.source != 'closing',
        Account.account_type == AccountType.EXPENSE,
    )
    if start_date is not None:
        query = query.filter(JournalEntry.entry_date >= start_date)
    if end_date is not None:
        query = query.filter(JournalEntry.entry_date <= end_date)
    if grant_id is not None:
        query = query.filter(JournalEntryLine.grant_id == grant_id)

    scope = []
    if project_id is not None:
        scope.append(JournalEntryLine.project_id == project_id)
    if project_ids is not None:
        scope.append(JournalEntryLine.project_id.in_(list(project_ids) or [-1]))
    if cost_center_id is not None:
        scope.append(JournalEntryLine.cost_center_id == cost_center_id)
    if account_id is not None:
        scope.append(JournalEntryLine.account_id == account_id)
    if account_ids is not None:
        scope.append(JournalEntryLine.account_id.in_(list(account_ids) or [-1]))

    if grant is not None:
        clauses = [JournalEntryLine.grant_id == grant.id]
        if grant.project_id and Grant.query.filter_by(project_id=grant.project_id).count() == 1:
            clauses.append(and_(JournalEntryLine.grant_id.is_(None),
                                JournalEntryLine.project_id == grant.project_id))
        query = query.filter(or_(*clauses))
        if scope:
            query = query.filter(*scope)
    elif budget_line_ids is not None:
        untagged = and_(JournalEntryLine.budget_line_id.is_(None), *scope) if scope else             JournalEntryLine.budget_line_id.is_(None)
        query = query.filter(or_(JournalEntryLine.budget_line_id.in_(list(budget_line_ids) or [-1]), untagged))
    elif scope:
        query = query.filter(*scope)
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
    """Filters for a grant's actual: its tagged lines within the grant period."""
    return {'grant': grant, 'start_date': grant.start_date, 'end_date': grant.end_date}


def grant_actual(grant):
    return actual_expenses(**grant_scope(grant))


def budget_scope(budget, line=None):
    """Filters for a budget (or one of its lines): its period, lines tagged with
    its budget line(s), and untagged lines of its project (for a line: also of
    its account and cost center)."""
    scope = {'start_date': budget.start_date, 'end_date': budget.end_date,
             'budget_line_ids': [line.id] if line is not None else [l.id for l in budget.lines]}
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


def grant_actuals(grants):
    """{grant id: actual} for many grants in three queries, same definition as
    grant_actual(): lines tagged with the grant inside its period, plus untagged
    lines of its project while the project has no other grant (G30)."""
    grants = list(grants)
    if not grants:
        return {}
    ids = [g.id for g in grants]
    project_ids = {g.project_id for g in grants if g.project_id}
    grants_per_project = dict(db.session.query(Grant.project_id, func.count(Grant.id))
                              .filter(Grant.project_id.in_(project_ids))
                              .group_by(Grant.project_id).all()) if project_ids else {}
    sole = [g.id for g in grants if g.project_id and grants_per_project.get(g.project_id) == 1]

    def summed(join_condition, grant_ids):
        if not grant_ids:
            return {}
        query = _filtered(db.session.query(Grant.id, func.sum(base_amount_expression())))
        query = query.join(Grant, join_condition).filter(
            Grant.id.in_(grant_ids),
            JournalEntry.entry_date >= Grant.start_date,
            JournalEntry.entry_date <= Grant.end_date,
        )
        return dict(query.group_by(Grant.id).all())

    tagged = summed(JournalEntryLine.grant_id == Grant.id, ids)
    untagged = summed(and_(JournalEntryLine.grant_id.is_(None), JournalEntryLine.project_id == Grant.project_id),
                      sole)
    return {gid: to_money((tagged.get(gid) or 0) + (untagged.get(gid) or 0)) for gid in ids}
