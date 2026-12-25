# backend/services/period_service.py
"""Fiscal years, accounting periods and the year-end close (G10).

Period states:
    open    postings allowed
    closed  no postings; can be reopened (period_manage)
    locked  no postings, final

Year-end close (year_end_close permission):
    1. every entry dated in the year must be posted (drafts and entries
       awaiting review block the close);
    2. a closing entry dated the last day of the year zeroes every revenue
       and expense account and carries the surplus or deficit to the closing
       account of the organization settings (3100 Unrestricted Net Assets by
       default). It is a system entry with source='closing';
    3. every period of the year is locked and the year is marked closed.
"""
import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func

from models import (db, Account, AccountType, AccountingPeriod, FiscalYear, JournalEntry,
                    JournalEntryLine)
from services import posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError

PERIOD_STATUSES = ('open', 'closed', 'locked')
TRANSITIONS = {
    ('open', 'closed'), ('closed', 'open'), ('open', 'locked'), ('closed', 'locked'),
}


def _month_end(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def monthly_ranges(start, end):
    """Calendar-month periods from start to end (partial months at the edges)."""
    ranges, cursor = [], start
    while cursor <= end:
        period_end = min(_month_end(cursor), end)
        ranges.append((cursor, period_end))
        cursor = period_end + timedelta(days=1)
    return ranges


def create_fiscal_year(name, start_date, end_date, user):
    if end_date <= start_date:
        raise PostingError('end_date must be after start_date')
    if (end_date - start_date).days > 400:
        raise PostingError('A fiscal year cannot be longer than about 13 months')
    if FiscalYear.query.filter_by(name=name).first():
        raise PostingError(f'Fiscal year {name} already exists', 409)
    overlap = FiscalYear.query.filter(FiscalYear.start_date <= end_date,
                                      FiscalYear.end_date >= start_date).first()
    if overlap:
        raise PostingError(f'Dates overlap fiscal year {overlap.name}', 409)

    year = FiscalYear(name=name, start_date=start_date, end_date=end_date, status='open')
    db.session.add(year)
    db.session.flush()
    for number, (period_start, period_end) in enumerate(monthly_ranges(start_date, end_date), start=1):
        db.session.add(AccountingPeriod(
            fiscal_year_id=year.id, period_number=number,
            name=f"{name}-P{number:02d} ({period_start.strftime('%b %Y')})",
            start_date=period_start, end_date=period_end, status='open'))
    db.session.flush()
    log_audit_trail('fiscal_years', year.id, 'INSERT',
                    new_values={'name': name, 'start_date': start_date.isoformat(),
                                'end_date': end_date.isoformat()}, user_id=user.id, commit=False)
    return year


def pending_entries(start_date, end_date):
    """Unposted entries dated in the range, by status."""
    rows = db.session.query(JournalEntry.status, func.count(JournalEntry.id)).filter(
        JournalEntry.is_posted.is_(False),
        JournalEntry.entry_date >= start_date, JournalEntry.entry_date <= end_date,
    ).group_by(JournalEntry.status).all()
    return {status: count for status, count in rows}


def set_period_status(period, new_status, user):
    if new_status not in PERIOD_STATUSES:
        raise PostingError(f"status must be one of {', '.join(PERIOD_STATUSES)}")
    if period.status == new_status:
        raise PostingError(f'Period {period.name} is already {new_status}', 409)
    if (period.status, new_status) not in TRANSITIONS:
        raise PostingError(f'A {period.status} period cannot be set to {new_status}', 409)
    if new_status == 'open' and period.fiscal_year.status == 'closed':
        raise PostingError('The fiscal year is closed; its periods cannot be reopened', 409)
    if new_status in ('closed', 'locked'):
        waiting = pending_entries(period.start_date, period.end_date)
        in_review = waiting.get('submitted', 0) + waiting.get('approved', 0)
        if in_review:
            raise PostingError(f'{in_review} entries in {period.name} are awaiting review; '
                               'post or reject them first', 409)
    old = period.status
    period.status = new_status
    period.closed_by = user.id if new_status != 'open' else None
    period.closed_at = datetime.utcnow() if new_status != 'open' else None
    log_audit_trail('accounting_periods', period.id, 'STATUS',
                    old_values={'status': old}, new_values={'status': new_status},
                    user_id=user.id, commit=False)
    return period


def closing_lines(year):
    """Lines of the closing entry for `year` (base currency) and the net result.

    Returns (lines, surplus) where surplus = revenue - expenses.
    """
    settings = posting.organization_settings()
    code = settings.closing_account_code if settings else '3100'
    closing_account = posting.account_by_code(code)
    if closing_account is None or closing_account.account_type != AccountType.EQUITY:
        raise PostingError(f'Closing account {code} is missing or is not a net assets account; '
                           'set closing_account_code in the organization settings', 409)
    if not closing_account.is_active or not closing_account.is_postable:
        raise PostingError(f'Closing account {code} must be active and postable', 409)

    balances = db.session.query(
        Account.id, Account.code,
        func.coalesce(func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit), 0).label('balance'),
    ).join(JournalEntryLine, JournalEntryLine.account_id == Account.id
    ).join(JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(
        JournalEntry.is_posted.is_(True),
        JournalEntry.entry_date >= year.start_date, JournalEntry.entry_date <= year.end_date,
        Account.account_type.in_([AccountType.REVENUE, AccountType.EXPENSE]),
    ).group_by(Account.id, Account.code).order_by(Account.code).all()

    lines, net_debit = [], Decimal('0')
    for row in balances:
        balance = posting.money(row.balance)  # debit - credit
        if balance == 0:
            continue
        # Post the opposite side to bring the account to zero
        if balance > 0:
            lines.append({'account_id': row.id, 'debit_amount': 0, 'credit_amount': balance,
                          'description': f'Close {row.code}'})
        else:
            lines.append({'account_id': row.id, 'debit_amount': -balance, 'credit_amount': 0,
                          'description': f'Close {row.code}'})
        net_debit += balance
    # net_debit = expenses - revenue = -surplus
    surplus = -net_debit
    if lines:
        if surplus > 0:
            lines.append({'account_id': closing_account.id, 'debit_amount': 0, 'credit_amount': surplus,
                          'description': f'Surplus {year.name} to net assets'})
        elif surplus < 0:
            lines.append({'account_id': closing_account.id, 'debit_amount': -surplus, 'credit_amount': 0,
                          'description': f'Deficit {year.name} to net assets'})
    return lines, surplus


def close_fiscal_year(year, user):
    if year.status == 'closed':
        raise PostingError(f'Fiscal year {year.name} is already closed', 409)
    waiting = pending_entries(year.start_date, year.end_date)
    if waiting:
        detail = ', '.join(f'{count} {status}' for status, count in sorted(waiting.items()))
        raise PostingError(f'Unposted entries in {year.name} ({detail}); post or delete them first', 409)

    lines, surplus = closing_lines(year)
    entry = None
    if lines:
        entry = posting.create_system_entry(
            year.end_date, f'Year-end closing {year.name}', lines, user,
            source='closing', reference_number=f'CLOSE:{year.name}',
            allow_closed_period=True, commit=False)
        year.closing_entry_id = entry.id
    for period in year.periods:
        period.status = 'locked'
        period.closed_by = period.closed_by or user.id
        period.closed_at = period.closed_at or datetime.utcnow()
    year.status = 'closed'
    year.closed_by = user.id
    year.closed_at = datetime.utcnow()
    log_audit_trail('fiscal_years', year.id, 'CLOSE',
                    new_values={'surplus': str(surplus),
                                'closing_entry': entry.entry_number if entry else None},
                    user_id=user.id, commit=False)
    return entry, surplus
