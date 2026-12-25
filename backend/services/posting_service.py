# backend/services/posting_service.py
"""The one way a journal entry reaches the books (Phase 3).

Every entry, whether manual, a reversal, a closing entry, a revaluation,
depreciation, an import or a document posting, goes through `post_entry`.
That function enforces:

* balance in the transaction currency and in the base currency (G16);
* active, postable accounts (G03);
* an open accounting period for the entry date (G10);
* for manual entries, the approval workflow and segregation of duties (G12);
* donor rules on grant-tagged lines, and no postings to closed grants or
  projects (G22, G23). Category overspend in warn mode is returned in
  entry.posting_warnings.

Base amounts: every line stores base_debit / base_credit = amount x the
entry's exchange rate, rounded to cents. Rounding can leave the base totals
a cent or two apart; the difference is put on the largest line of the short
side so the entry balances in both currencies.
"""
from flask import g
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from models import (db, Account, AccountingPeriod, Currency, ExchangeRate, FiscalYear,
                    JournalEntry, JournalEntryLine, JournalEntryType, OrganizationSettings)
from services.audit_service import log_audit_trail
from utils.numbering import save_with_unique_number

CENT = Decimal('0.01')
# Rounding beyond this is a data error, not rounding
MAX_ROUNDING_ADJUSTMENT = Decimal('0.05')

STATUS_DRAFT, STATUS_SUBMITTED, STATUS_APPROVED, STATUS_POSTED = 'draft', 'submitted', 'approved', 'posted'
MANUAL_SOURCES = ('manual',)


class PostingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def money(value):
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- settings
def organization_settings():
    """The settings row, read once per request (serializers call this per entry).

    The cached instance is reused only while it is still attached to the
    current session; after a commit it reloads its values on access as usual.
    """
    try:
        cached = g.get('_organization_settings')
    except RuntimeError:  # outside an app context
        cached = None
    if cached is not None and cached in db.session:
        return cached
    settings = OrganizationSettings.query.order_by(OrganizationSettings.id).first()
    try:
        g._organization_settings = settings
    except RuntimeError:
        pass
    return settings


def base_currency():
    """The base currency named in the organization settings (falls back to the
    currency flagged is_base_currency)."""
    settings = organization_settings()
    if settings is not None and settings.base_currency is not None:
        return settings.base_currency
    return Currency.query.filter_by(is_base_currency=True).first()


def base_currency_code():
    currency = base_currency()
    return currency.code if currency else None


def is_base(currency):
    base = base_currency()
    return base is not None and currency is not None and currency.id == base.id


def rate_for(currency, on_date):
    """Latest stored rate for `currency` on or before `on_date` (base units per unit)."""
    if is_base(currency):
        return Decimal('1')
    rate = ExchangeRate.query.filter(
        ExchangeRate.currency_id == currency.id, ExchangeRate.rate_date <= on_date
    ).order_by(ExchangeRate.rate_date.desc(), ExchangeRate.id.desc()).first()
    return Decimal(str(rate.rate)) if rate else None


def account_by_code(code):
    return Account.query.filter_by(code=code).first() if code else None


# --------------------------------------------------------------------------- base amounts
def apply_base_amounts(lines, exchange_rate):
    """Fill base_debit / base_credit on line objects (or dicts) from the rate."""
    rate = Decimal(str(exchange_rate or 1))

    def get(line, key):
        return line[key] if isinstance(line, dict) else getattr(line, key)

    def put(line, key, value):
        if isinstance(line, dict):
            line[key] = value
        else:
            setattr(line, key, value)

    for line in lines:
        put(line, 'base_debit', money(Decimal(str(get(line, 'debit_amount') or 0)) * rate))
        put(line, 'base_credit', money(Decimal(str(get(line, 'credit_amount') or 0)) * rate))

    debit = sum((get(l, 'base_debit') for l in lines), Decimal('0'))
    credit = sum((get(l, 'base_credit') for l in lines), Decimal('0'))
    difference = debit - credit
    if difference == 0:
        return lines
    if abs(difference) > MAX_ROUNDING_ADJUSTMENT:
        raise PostingError('Base currency amounts do not balance')
    # Short side gets the difference, on its largest line
    side = 'base_credit' if difference > 0 else 'base_debit'
    candidates = [l for l in lines if get(l, side) > 0]
    target = max(candidates, key=lambda l: get(l, side))
    put(target, side, get(target, side) + abs(difference))
    return lines


# --------------------------------------------------------------------------- periods
def period_for(entry_date):
    return AccountingPeriod.query.filter(
        AccountingPeriod.start_date <= entry_date, AccountingPeriod.end_date >= entry_date
    ).first()


def check_period_open(entry_date, allow_closed=False):
    """Raise unless postings are allowed on entry_date.

    While no fiscal year is defined at all, every date is open (installations
    that have not set up periods yet keep working). Once fiscal years exist,
    the date must fall in a period that is open (or closed, for the year-end
    closing entry); locked periods never take postings.
    """
    if FiscalYear.query.first() is None:
        return None
    period = period_for(entry_date)
    if period is None:
        raise PostingError(f'No accounting period covers {entry_date.isoformat()}. '
                           'Create the fiscal year first.', 409)
    if period.status == 'locked':
        raise PostingError(f'Period {period.name} is locked; nothing can be posted to it', 409)
    if period.status == 'closed' and not allow_closed:
        raise PostingError(f'Period {period.name} is closed; reopen it to post', 409)
    return period


# --------------------------------------------------------------------------- workflow
def entry_base_total(entry):
    return sum((money(l.base_debit) for l in entry.lines), Decimal('0'))


def requires_approval(entry):
    settings = organization_settings()
    threshold = money(settings.journal_approval_threshold) if settings else Decimal('0')
    return entry_base_total(entry) >= threshold


def segregation_enforced():
    settings = organization_settings()
    return True if settings is None else bool(settings.enforce_segregation_of_duties)


def check_reviewer_id(preparer_id, user, action, what='entry'):
    """The preparer of a document may not approve or post it."""
    if segregation_enforced() and preparer_id is not None and user.id == preparer_id:
        raise PostingError(f'You prepared this {what}; another user must {action} it', 403)


def check_reviewer(entry, user, action):
    check_reviewer_id(entry.created_by, user, action)


# --------------------------------------------------------------------------- posting
def validate_for_posting(entry, allow_closed_period=False):
    lines = list(entry.lines)
    if len(lines) < 2:
        raise PostingError('Cannot post: an entry needs at least two lines')
    debit = sum((money(l.debit_amount) for l in lines), Decimal('0'))
    credit = sum((money(l.credit_amount) for l in lines), Decimal('0'))
    if debit != credit:
        raise PostingError('Cannot post: entry lines are not balanced')
    base_debit = sum((money(l.base_debit) for l in lines), Decimal('0'))
    base_credit = sum((money(l.base_credit) for l in lines), Decimal('0'))
    if base_debit != base_credit:
        raise PostingError('Cannot post: base currency amounts are not balanced')
    if base_debit == 0:
        raise PostingError('Cannot post: entry has no amounts')
    for line in lines:
        account = line.account or db.session.get(Account, line.account_id)
        if account is None or not account.is_active:
            raise PostingError(f'Cannot post: account {line.account_id} is missing or inactive')
        if not account.is_postable:
            raise PostingError(f'Cannot post: {account.code} {account.name} is a header account')
    check_period_open(entry.entry_date, allow_closed=allow_closed_period)
    # Donor rules, closed grants and closed projects (G22, G23)
    from services import grant_service
    entry.posting_warnings = grant_service.check_entry(entry)


def post_entry(entry, user, system=False, allow_closed_period=False):
    """Post `entry` (no commit).

    system=True is for entries generated from an approved business event
    (reversal, closing, revaluation, depreciation, documents): the workflow
    checks of manual entries do not apply, every other check does.
    """
    if entry.is_posted:
        raise PostingError('Journal entry already posted')
    if not system:
        if entry.status not in (STATUS_SUBMITTED, STATUS_APPROVED):
            raise PostingError('Submit the entry before posting it')
        check_reviewer(entry, user, 'post')
        if entry.status != STATUS_APPROVED and requires_approval(entry):
            raise PostingError('This entry must be approved before it is posted')
    validate_for_posting(entry, allow_closed_period=allow_closed_period)
    entry.is_posted = True
    entry.status = STATUS_POSTED
    entry.posted_at = datetime.utcnow()
    entry.posted_by = user.id
    log_audit_trail('journal_entries', entry.id, 'POST',
                    old_values={'is_posted': False},
                    new_values={'is_posted': True, 'posted_at': entry.posted_at.isoformat(),
                                'posted_by': user.id, 'source': entry.source},
                    user_id=user.id, commit=False)
    return entry


def create_system_entry(entry_date, description, lines, user, source, reference_number=None,
                        currency=None, exchange_rate=None, allow_closed_period=False, commit=True,
                        post=True):
    """Create and post an entry generated by the system.

    post=False leaves the entry *submitted* instead (every posting check has
    still passed), so it goes through the normal review/approval workflow.

    lines: dicts with account_id, debit_amount, credit_amount and optional
    cost_center_id, project_id, description, and base_debit/base_credit to
    override the computed base amounts (revaluation lines carry no
    transaction amount). Returns the posted entry; commits by default.
    """
    currency = currency or base_currency()
    if currency is None:
        raise PostingError('No base currency configured')
    rate = Decimal('1') if is_base(currency) else Decimal(str(exchange_rate or 0))
    if rate <= 0:
        raise PostingError(f'No exchange rate for {currency.code}')

    prepared = []
    for number, line in enumerate(lines, start=1):
        row = {
            'account_id': line['account_id'],
            'cost_center_id': line.get('cost_center_id'),
            'project_id': line.get('project_id'),
            'description': line.get('description'),
            'debit_amount': money(line.get('debit_amount')),
            'credit_amount': money(line.get('credit_amount')),
            'line_number': number,
        }
        for extra in ('grant_id', 'activity_id', 'budget_line_id'):
            if line.get(extra) is not None and hasattr(JournalEntryLine, extra):
                row[extra] = line[extra]
        prepared.append(row)
    overrides = any('base_debit' in l or 'base_credit' in l for l in lines)
    if overrides:
        for row, line in zip(prepared, lines):
            row['base_debit'] = money(line.get('base_debit', row['debit_amount'] * rate))
            row['base_credit'] = money(line.get('base_credit', row['credit_amount'] * rate))
    else:
        apply_base_amounts(prepared, rate)

    total_debit = sum((r['debit_amount'] for r in prepared), Decimal('0'))
    total_credit = sum((r['credit_amount'] for r in prepared), Decimal('0'))

    def build(number):
        entry = JournalEntry(
            entry_number=number, entry_date=entry_date, description=description,
            entry_type=JournalEntryType.AUTOMATED if source != 'reversal' else JournalEntryType.MANUAL,
            reference_number=reference_number, total_debit=total_debit, total_credit=total_credit,
            currency_id=currency.id, exchange_rate=rate, created_by=user.id,
            status=STATUS_DRAFT, source=source,
        )
        db.session.add(entry)
        db.session.flush()
        for row in prepared:
            entry.lines.append(JournalEntryLine(**row))
        db.session.flush()
        log_audit_trail('journal_entries', entry.id, 'INSERT',
                        new_values={'entry_number': number, 'source': source,
                                    'entry_date': entry_date.isoformat(),
                                    'total_base': str(sum((r['base_debit'] for r in prepared), Decimal('0')))},
                        user_id=user.id, commit=False)
        if post:
            post_entry(entry, user, system=True, allow_closed_period=allow_closed_period)
        else:
            validate_for_posting(entry, allow_closed_period=allow_closed_period)
            entry.status = STATUS_SUBMITTED
            entry.submitted_by = user.id
            entry.submitted_at = datetime.utcnow()
        return entry

    prefix = f"JE{entry_date.strftime('%Y%m')}"
    if commit:
        return save_with_unique_number(build, JournalEntry.entry_number, prefix, 4)
    from utils.numbering import next_number
    return build(next_number(JournalEntry.entry_number, prefix, 4))
