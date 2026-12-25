# backend/services/grant_service.py
"""Advanced grant management (G22).

Funding
    on_receipt grants: a received tranche posts Dr bank / Cr grant revenue.
    on_award grants: recognition posts Dr grants receivable / Cr grant
    revenue for the whole grant; tranches then post Dr bank / Cr receivable.
    Grant revenue is restricted revenue (Account.donor_restricted).

Release from restriction
    Spending a grant satisfies the donor's restriction. The release entry
    moves that amount from the restricted to the unrestricted side:
        Dr net assets released - with donor restrictions    (4910)
        Cr net assets released - without donor restrictions (4920)
    Both are revenue accounts, so total revenue does not change; at year end
    the restricted side closes to restricted net assets (3200) and the rest
    to unrestricted net assets (3100).

Donor rules, checked whenever an entry with grant-tagged expense lines is
posted (posting_service.validate_for_posting calls check_entry):
    * a closed grant or closed project takes no postings;
    * cost eligibility rules: not_allowed, max_amount, max_percent;
    * when the grant has donor budget categories, the account must belong to
      one, and spending over budget x (1 + flexibility) is a warning or is
      refused depending on budget_control_mode.

Closeout settles the grant: releases what was spent, writes off a receivable
not collected (on_award), then refunds the unspent balance to the donor
(Cr refundable to donors, 2130) or keeps it (released to unrestricted), and
closes the grant to postings.

Amounts in the ledger are base currency. Donor reports also show grant
currency: lines entered in the grant currency keep their own amount, others
are converted at the grant's funding rate (weighted average rate of the
tranches received, else the latest stored rate).
"""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func

from models import (db, Account, AccountType, CostEligibilityRule, Grant, GrantStatus, GrantTranche,
                    JournalEntry, JournalEntryLine, Project)
from services import posting_service as posting
from services.actuals_service import actual_expenses_by, grant_actual, grant_scope, monthly_actuals
from services.audit_service import log_audit_trail
from services.posting_service import PostingError

RULE_TYPES = ('not_allowed', 'max_amount', 'max_percent')
UNPOSTED = ('draft', 'submitted', 'approved')


# --------------------------------------------------------------------------- accounts
def _settings_code(attribute, default):
    settings = posting.organization_settings()
    return getattr(settings, attribute, None) or default if settings else default


def policy_account(attribute, default, account_type, label):
    code = _settings_code(attribute, default)
    account = posting.account_by_code(code)
    if account is None or account.account_type != account_type or not account.is_active:
        raise PostingError(f'{label} account {code} is missing, inactive or of the wrong type; '
                           f'set {attribute} in the organization settings', 409)
    return account


def revenue_account(grant):
    if grant.revenue_account_id:
        account = db.session.get(Account, grant.revenue_account_id)
        if account is not None:
            return account
    return policy_account('grant_revenue_account_code', '4100', AccountType.REVENUE, 'Grant revenue')


def receivable_account():
    return policy_account('grant_receivable_account_code', '1121', AccountType.ASSET, 'Grants receivable')


def release_accounts():
    restricted = policy_account('release_restricted_account_code', '4910', AccountType.REVENUE,
                                'Released from restriction (with donor restrictions)')
    unrestricted = policy_account('release_unrestricted_account_code', '4920', AccountType.REVENUE,
                                  'Released from restriction (without donor restrictions)')
    if not restricted.donor_restricted:
        raise PostingError(f'Account {restricted.code} must be marked donor restricted', 409)
    return restricted, unrestricted


def refund_account():
    return policy_account('donor_refund_account_code', '2130', AccountType.LIABILITY, 'Refundable to donors')


def account_subtree_ids(account_id):
    """The account and all its sub-accounts."""
    children = defaultdict(list)
    for child_id, parent_id in db.session.query(Account.id, Account.parent_id).all():
        children[parent_id].append(child_id)
    result, stack = set(), [account_id]
    while stack:
        current = stack.pop()
        if current in result:
            continue
        result.add(current)
        stack.extend(children.get(current, []))
    return result


# --------------------------------------------------------------------------- currency
def funding_rate(grant):
    """Base units per grant currency unit."""
    if posting.is_base(grant.currency):
        return Decimal('1')
    received = [t for t in grant.tranches if t.status == 'received' and t.exchange_rate]
    weight = sum((Decimal(str(t.received_amount)) for t in received), Decimal('0'))
    if weight > 0:
        return sum((Decimal(str(t.received_amount)) * Decimal(str(t.exchange_rate)) for t in received),
                   Decimal('0')) / weight
    return posting.rate_for(grant.currency, date.today())


def to_grant_currency(base_amount, grant):
    rate = funding_rate(grant)
    if not rate:
        return None
    return posting.money(Decimal(str(base_amount)) / rate)


def is_closed(grant):
    return grant.closed_at is not None


def _require_open(grant):
    if is_closed(grant):
        raise PostingError(f'Grant {grant.grant_number} is closed', 409)


def _grant_line(grant, account, debit, credit, description):
    return {'account_id': account.id, 'debit_amount': debit, 'credit_amount': credit,
            'description': description, 'grant_id': grant.id, 'project_id': grant.project_id}


# --------------------------------------------------------------------------- funding
def recognize(grant, user, on_date, exchange_rate=None):
    """on_award grants: record the whole grant as revenue and a receivable."""
    _require_open(grant)
    if grant.revenue_recognition != 'on_award':
        raise PostingError('Only grants recognized on award are recorded this way; '
                           'this grant records revenue when tranches are received', 409)
    if grant.recognition_entry_id:
        raise PostingError('This grant has already been recognized', 409)
    rate = _rate(grant, on_date, exchange_rate)
    revenue, receivable = revenue_account(grant), receivable_account()
    entry = posting.create_system_entry(
        on_date, f'Grant awarded {grant.grant_number} - {grant.donor.name}',
        [_grant_line(grant, receivable, grant.amount, 0, f'Receivable {grant.grant_number}'),
         _grant_line(grant, revenue, 0, grant.amount, f'Grant revenue {grant.grant_number}')],
        user, source='grant', reference_number=f'GRANT:{grant.grant_number}',
        currency=grant.currency, exchange_rate=rate, commit=False)
    grant.recognition_entry_id = entry.id
    log_audit_trail('grants', grant.id, 'RECOGNIZE', new_values={'entry': entry.entry_number},
                    user_id=user.id, commit=False)
    return entry


def _rate(grant, on_date, exchange_rate):
    if posting.is_base(grant.currency):
        return Decimal('1')
    if exchange_rate not in (None, ''):
        rate = Decimal(str(exchange_rate))
    else:
        rate = posting.rate_for(grant.currency, on_date)
    if not rate or rate <= 0:
        raise PostingError(f'No exchange rate for {grant.currency.code} on {on_date.isoformat()}; '
                           'give exchange_rate')
    return rate


def received_total(grant):
    return sum((posting.money(t.received_amount) for t in grant.tranches if t.status == 'received'),
               Decimal('0'))


def receive_tranche(tranche, bank_account, amount, on_date, user, exchange_rate=None):
    grant = tranche.grant
    _require_open(grant)
    if tranche.status != 'planned':
        raise PostingError(f'Tranche {tranche.tranche_number} is {tranche.status}', 409)
    if bank_account is None or not bank_account.is_active:
        raise PostingError('bank_account_id is required and must be an active bank account')
    if bank_account.currency_id != grant.currency_id:
        raise PostingError('Receive the tranche into a bank account in the grant currency')
    amount = posting.money(amount if amount not in (None, '') else tranche.amount)
    if amount <= 0:
        raise PostingError('The amount received must be positive')
    if received_total(grant) + amount > posting.money(grant.amount):
        raise PostingError(f'Receipts would exceed the grant amount ({posting.money(grant.amount)})', 409)
    if grant.revenue_recognition == 'on_award':
        if not grant.recognition_entry_id:
            raise PostingError('Recognize the grant (on award) before receiving tranches', 409)
        credit = receivable_account()
    else:
        credit = revenue_account(grant)
    rate = _rate(grant, on_date, exchange_rate)
    entry = posting.create_system_entry(
        on_date, f'Grant {grant.grant_number} tranche {tranche.tranche_number} received',
        [_grant_line(grant, bank_account.account, amount, 0, f'{grant.donor.name} tranche {tranche.tranche_number}'),
         _grant_line(grant, credit, 0, amount, f'Grant {grant.grant_number} tranche {tranche.tranche_number}')],
        user, source='grant', reference_number=f'TRN:{grant.grant_number}:{tranche.tranche_number}',
        currency=grant.currency, exchange_rate=rate, commit=False)
    tranche.status = 'received'
    tranche.received_amount = amount
    tranche.received_date = on_date
    tranche.exchange_rate = rate
    tranche.bank_account_id = bank_account.id
    tranche.journal_entry_id = entry.id
    tranche.received_by = user.id
    log_audit_trail('grant_tranches', tranche.id, 'RECEIVE',
                    new_values={'amount': str(amount), 'entry': entry.entry_number}, user_id=user.id, commit=False)
    return entry


# --------------------------------------------------------------------------- ledger balances
def _ledger_sum(grant, account_filter, as_of=None):
    """SUM(base_credit - base_debit) of posted lines tagged with the grant."""
    query = db.session.query(
        func.coalesce(func.sum(JournalEntryLine.base_credit - JournalEntryLine.base_debit), 0)
    ).join(JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).join(Account, JournalEntryLine.account_id == Account.id
    ).filter(JournalEntry.is_posted.is_(True), JournalEntry.source != 'closing',
             JournalEntryLine.grant_id == grant.id, account_filter)
    if as_of is not None:
        query = query.filter(JournalEntry.entry_date <= as_of)
    return posting.money(query.scalar())


def restricted_balance(grant, as_of=None):
    """Restricted revenue of the grant not yet released (base currency)."""
    return _ledger_sum(grant, Account.donor_restricted.is_(True), as_of)


def released_total(grant, as_of=None):
    restricted, _ = release_accounts()
    return -_ledger_sum(grant, Account.id == restricted.id, as_of)


def receivable_balance(grant, as_of=None):
    receivable = posting.account_by_code(_settings_code('grant_receivable_account_code', '1121'))
    if receivable is None:
        return Decimal('0.00')
    return -_ledger_sum(grant, Account.id == receivable.id, as_of)


def spent(grant, as_of=None):
    scope = grant_scope(grant)
    if as_of is not None:
        scope['end_date'] = min(as_of, grant.end_date)
    from services.actuals_service import actual_expenses
    return actual_expenses(**scope)


def releasable(grant, as_of):
    """Spending not yet released, limited to the restricted funds available."""
    restricted, _ = release_accounts()
    already = released_total(grant, as_of)
    available = restricted_balance(grant, as_of)
    return max(Decimal('0'), min(spent(grant, as_of) - already, available))


def release(grant, as_of, user):
    """Post the release from restriction up to `as_of`. Returns the entry or None."""
    restricted, unrestricted = release_accounts()
    revenue = revenue_account(grant)
    if not revenue.donor_restricted:
        raise PostingError(f'Grant revenue account {revenue.code} is not marked donor restricted, '
                           'so there is no restriction to release', 409)
    amount = releasable(grant, as_of)
    if amount <= 0:
        return None
    entry = posting.create_system_entry(
        as_of, f'Release from restriction {grant.grant_number} to {as_of.isoformat()}',
        [_grant_line(grant, restricted, amount, 0, f'Released {grant.grant_number}'),
         _grant_line(grant, unrestricted, 0, amount, f'Released {grant.grant_number}')],
        user, source='restriction_release', reference_number=f'REL:{grant.grant_number}:{as_of.isoformat()}',
        commit=False)
    log_audit_trail('grants', grant.id, 'RELEASE', new_values={'amount': str(amount), 'as_of': as_of.isoformat()},
                    user_id=user.id, commit=False)
    return entry


# --------------------------------------------------------------------------- donor rules
def rules_for(grant):
    return CostEligibilityRule.query.filter(
        CostEligibilityRule.is_active.is_(True),
        db.or_(CostEligibilityRule.grant_id == grant.id, CostEligibilityRule.donor_id == grant.donor_id),
    ).order_by(CostEligibilityRule.id).all()


def _charged(grant, account_ids):
    """Grant-tagged posted spending on these accounts (base)."""
    return sum((row.actual for row in actual_expenses_by(JournalEntryLine.account_id, grant_id=grant.id,
                                                         account_ids=account_ids)), Decimal('0'))


def category_of(grant, account_id, subtrees=None):
    for category in grant.budget_categories:
        ids = subtrees[category.id] if subtrees else _category_accounts(category)
        if account_id in ids:
            return category
    return None


def _category_accounts(category):
    ids = set()
    for account in category.accounts:
        ids |= account_subtree_ids(account.id)
    return ids


def check_entry(entry):
    """Donor rules for an entry about to be posted. Raises PostingError for a
    breach; returns warnings for category overspend in warn mode."""
    warnings = []
    lines = list(entry.lines)
    project_ids = {l.project_id for l in lines if l.project_id}
    if project_ids and entry.source != 'closing':
        for project in Project.query.filter(Project.id.in_(project_ids)).all():
            if project.status == 'closed':
                raise PostingError(f'Project {project.code} is closed; nothing can be posted to it', 409)

    by_grant = defaultdict(list)
    for line in lines:
        if line.grant_id:
            by_grant[line.grant_id].append(line)
    for grant_id, grant_lines in by_grant.items():
        grant = db.session.get(Grant, grant_id)
        if grant is None:
            continue
        if is_closed(grant) and entry.source != 'closing':
            raise PostingError(f'Grant {grant.grant_number} is closed; nothing can be posted to it', 409)
        expense_lines = []
        for line in grant_lines:
            account = line.account or db.session.get(Account, line.account_id)
            if account is not None and account.account_type == AccountType.EXPENSE:
                expense_lines.append((line, account))
        if not expense_lines:
            continue
        warnings += _check_rules(grant, expense_lines)
        warnings += _check_categories(grant, expense_lines)
    return warnings


def _net(line):
    return posting.money(line.base_debit) - posting.money(line.base_credit)


def _check_rules(grant, expense_lines):
    rules = rules_for(grant)
    if not rules:
        return []
    for rule in rules:
        subtree = account_subtree_ids(rule.account_id)
        here = [(l, a) for l, a in expense_lines if a.id in subtree]
        if not here:
            continue
        added = sum((_net(l) for l, _ in here), Decimal('0'))
        if added <= 0:
            continue  # refunds and reclassifications out are always allowed
        label = rule.description or f'{rule.account.code} {rule.account.name}'
        if rule.rule_type == 'not_allowed':
            raise PostingError(f'Not eligible under the rules of grant {grant.grant_number}: {label}', 409)
        if rule.rule_type == 'max_amount':
            cap = posting.money(rule.value)
        elif rule.rule_type == 'max_percent':
            cap = posting.money(Decimal(str(grant.amount)) * Decimal(str(rule.value)) / 100)
        else:
            continue
        total = to_grant_currency(_charged(grant, subtree) + added, grant)
        if total is not None and total > cap:
            raise PostingError(f'Grant {grant.grant_number}: {label} would reach {total} against a limit of '
                               f'{cap} {grant.currency.code}', 409)
    return []


def _check_categories(grant, expense_lines):
    categories = list(grant.budget_categories)
    if not categories:
        return []
    from services.budget_control import control_mode
    mode = control_mode()
    subtrees = {c.id: _category_accounts(c) for c in categories}
    added = defaultdict(Decimal)
    for line, account in expense_lines:
        category = category_of(grant, account.id, subtrees)
        if category is None:
            raise PostingError(f'Account {account.code} {account.name} is not in the donor budget of grant '
                               f'{grant.grant_number}', 409)
        added[category.id] += _net(line)
    if mode == 'off':
        return []
    warnings = []
    for category in categories:
        if added.get(category.id, 0) <= 0:
            continue
        total = to_grant_currency(_charged(grant, subtrees[category.id]) + added[category.id], grant)
        flex = Decimal(str(category.flexibility_pct if category.flexibility_pct is not None else grant.flexibility_pct))
        limit = posting.money(Decimal(str(category.budgeted_amount)) * (1 + flex / 100))
        if total is not None and total > limit:
            message = (f'Grant {grant.grant_number} category {category.code} would reach {total} against '
                       f'{posting.money(category.budgeted_amount)} plus {flex}% flexibility')
            if mode == 'block':
                raise PostingError(message, 409)
            warnings.append({'grant_id': grant.id, 'category_id': category.id, 'message': message})
    return warnings


# --------------------------------------------------------------------------- reporting
def category_report(grant, as_of=None):
    """Rows per donor budget category: budget, actual (base and grant currency)."""
    scope = grant_scope(grant)
    if as_of is not None:
        scope['end_date'] = min(as_of, grant.end_date)
    by_account = {row[0]: row.actual for row in actual_expenses_by(JournalEntryLine.account_id, **scope)}
    in_grant_currency = _grant_currency_by_account(grant, scope)
    categories = list(grant.budget_categories)
    subtrees = {c.id: _category_accounts(c) for c in categories}
    rows = {c.id: {'base': Decimal('0'), 'grant': Decimal('0')} for c in categories}
    unmapped = {'base': Decimal('0'), 'grant': Decimal('0'), 'accounts': []}
    for account_id, amount in by_account.items():
        category = category_of(grant, account_id, subtrees) if categories else None
        target = rows[category.id] if category else unmapped
        target['base'] += amount
        target['grant'] += in_grant_currency.get(account_id, Decimal('0'))
        if category is None and amount:
            account = db.session.get(Account, account_id)
            unmapped['accounts'].append({'code': account.code, 'name': account.name, 'amount': float(amount)})

    result = []
    for category in categories:
        budget = posting.money(category.budgeted_amount)
        flex = Decimal(str(category.flexibility_pct if category.flexibility_pct is not None else grant.flexibility_pct))
        actual = posting.money(rows[category.id]['grant'])
        result.append({
            'id': category.id, 'code': category.code, 'name': category.name,
            'budgeted': float(budget), 'actual': float(actual),
            'actual_base': float(rows[category.id]['base']),
            'variance': float(budget - actual),
            'utilization_pct': float(actual / budget * 100) if budget else 0.0,
            'flexibility_pct': float(flex),
            'over_flexibility': actual > posting.money(budget * (1 + flex / 100)),
            'accounts': [{'id': a.id, 'code': a.code, 'name': a.name} for a in category.accounts],
        })
    return result, {'actual': float(posting.money(unmapped['grant'])), 'actual_base': float(unmapped['base']),
                    'accounts': unmapped['accounts']}


def _grant_currency_by_account(grant, scope):
    """Spending per account in grant currency: own amounts for lines entered in
    the grant currency, base amounts at the funding rate for the others."""
    from services.actuals_service import _filtered
    rows = _filtered(db.session.query(
        JournalEntryLine.account_id, JournalEntry.currency_id,
        func.sum(JournalEntryLine.debit_amount - JournalEntryLine.credit_amount).label('own'),
        func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit).label('base'),
    ), **scope).group_by(JournalEntryLine.account_id, JournalEntry.currency_id).all()
    rate = funding_rate(grant) or Decimal('1')
    result = defaultdict(Decimal)
    for account_id, currency_id, own, base in rows:
        if currency_id == grant.currency_id:
            result[account_id] += Decimal(str(own or 0))
        else:
            result[account_id] += Decimal(str(base or 0)) / rate
    return {k: posting.money(v) for k, v in result.items()}


def financial_report(grant, as_of=None):
    """The donor financial report, with a check against the ledger."""
    as_of = as_of or date.today()
    categories, unmapped = category_report(grant, as_of)
    report_base = sum((Decimal(str(c['actual_base'])) for c in categories), Decimal('0')) + \
        Decimal(str(unmapped['actual_base']))
    ledger = spent(grant, as_of)
    report_grant_ccy = sum((Decimal(str(c['actual'])) for c in categories), Decimal('0')) + \
        Decimal(str(unmapped['actual']))
    received = received_total(grant)
    scope = grant_scope(grant)
    scope['end_date'] = min(as_of, grant.end_date)
    try:
        released = float(released_total(grant, as_of))
        restricted = float(restricted_balance(grant, as_of))
    except PostingError:
        released, restricted = None, None
    return {
        'grant': {
            'id': grant.id, 'grant_number': grant.grant_number, 'title': grant.title,
            'donor': grant.donor.name, 'project': grant.project.name if grant.project else None,
            'currency': grant.currency.code, 'amount': float(grant.amount),
            'start_date': grant.start_date.isoformat(), 'end_date': grant.end_date.isoformat(),
            'status': 'closed' if is_closed(grant) else (grant.status.value if grant.status else None),
            'revenue_recognition': grant.revenue_recognition,
            'cost_share_required': float(grant.cost_share_amount or 0),
        },
        'as_of': as_of.isoformat(),
        'base_currency': posting.base_currency_code(),
        'funding_rate': float(funding_rate(grant) or 0),
        'tranches': [serialize_tranche(t) for t in grant.tranches],
        'funds': {
            'received': float(received),
            'spent': float(posting.money(report_grant_ccy)),
            'balance': float(received - posting.money(report_grant_ccy)),
            'remaining_to_receive': float(posting.money(grant.amount) - received),
            'released_from_restriction_base': released,
            'restricted_balance_base': restricted,
        },
        'categories': categories,
        'unbudgeted': unmapped,
        'monthly': [{'period': f'{y}-{m:02d}', 'amount_base': float(a)} for y, m, a in monthly_actuals(**scope)],
        'rules': [serialize_rule(r) for r in rules_for(grant)],
        'ledger_check': {
            'report_total_base': float(posting.money(report_base)),
            'ledger_total_base': float(ledger),
            'difference': float(posting.money(report_base) - ledger),
            'matches': posting.money(report_base) == ledger,
        },
    }


# --------------------------------------------------------------------------- closeout
def pending_entry_count(grant_id=None, project_id=None):
    query = db.session.query(func.count(func.distinct(JournalEntry.id))).join(
        JournalEntryLine, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(JournalEntry.status.in_(UNPOSTED))
    if grant_id is not None:
        query = query.filter(JournalEntryLine.grant_id == grant_id)
    if project_id is not None:
        query = query.filter(JournalEntryLine.project_id == project_id)
    return query.scalar() or 0


def closeout_preview(grant, close_date):
    restricted, _ = release_accounts()
    to_release = releasable(grant, close_date)
    uncollected = receivable_balance(grant, close_date) if grant.revenue_recognition == 'on_award' else Decimal('0')
    remaining = restricted_balance(grant, close_date) - to_release - uncollected
    return {
        'close_date': close_date.isoformat(),
        'pending_entries': pending_entry_count(grant_id=grant.id),
        'planned_tranches': [t.tranche_number for t in grant.tranches if t.status == 'planned'],
        'to_release': float(to_release),
        'uncollected_receivable': float(uncollected),
        'unspent_balance': float(max(Decimal('0'), remaining)),
        'spent': float(spent(grant, close_date)),
        'received': float(received_total(grant)),
    }


def closeout(grant, close_date, treatment, user, notes=None):
    _require_open(grant)
    if treatment not in ('refund', 'retain'):
        raise PostingError("treatment must be 'refund' (return unspent funds) or 'retain' (donor allows keeping them)")
    pending = pending_entry_count(grant_id=grant.id)
    if pending:
        raise PostingError(f'{pending} unposted entries are tagged with this grant; post or delete them first', 409)

    release_entry = release(grant, close_date, user)
    restricted_release, unrestricted_release = release_accounts()
    revenue = revenue_account(grant)
    lines = []
    uncollected = receivable_balance(grant, close_date) if grant.revenue_recognition == 'on_award' else Decimal('0')
    if uncollected > 0:
        receivable = receivable_account()
        lines += [_grant_line(grant, revenue, uncollected, 0, 'Grant amount not received'),
                  _grant_line(grant, receivable, 0, uncollected, 'Write off uncollected grant')]
    unspent = restricted_balance(grant, close_date) - uncollected
    if unspent > 0:
        if treatment == 'refund':
            lines += [_grant_line(grant, revenue, unspent, 0, 'Unspent funds returned to donor'),
                      _grant_line(grant, refund_account(), 0, unspent, f'Refundable to {grant.donor.name}')]
        else:
            lines += [_grant_line(grant, restricted_release, unspent, 0, 'Unspent funds retained'),
                      _grant_line(grant, unrestricted_release, 0, unspent, 'Unspent funds retained')]
    entry = None
    if lines:
        entry = posting.create_system_entry(
            close_date, f'Grant closeout {grant.grant_number}', lines, user, source='grant_closeout',
            reference_number=f'CLOSEOUT:{grant.grant_number}', commit=False)
    cancelled = []
    for tranche in grant.tranches:
        if tranche.status == 'planned':
            tranche.status = 'cancelled'
            cancelled.append(tranche.tranche_number)
    grant.status = GrantStatus.COMPLETED
    grant.closed_at = datetime.utcnow()
    grant.closed_by = user.id
    grant.closeout_treatment = treatment
    grant.closeout_notes = notes
    grant.closeout_entry_id = entry.id if entry else None
    log_audit_trail('grants', grant.id, 'CLOSEOUT', new_values={
        'treatment': treatment, 'unspent': str(max(unspent, Decimal('0'))),
        'released': str(release_entry.total_debit) if release_entry else '0',
        'entry': entry.entry_number if entry else None, 'cancelled_tranches': cancelled,
    }, user_id=user.id, commit=False)
    return {'release_entry': release_entry, 'closeout_entry': entry,
            'unspent': max(unspent, Decimal('0')), 'cancelled_tranches': cancelled}


# --------------------------------------------------------------------------- serializers
def serialize_tranche(t):
    return {
        'id': t.id, 'grant_id': t.grant_id, 'tranche_number': t.tranche_number, 'description': t.description,
        'expected_date': t.expected_date.isoformat(), 'amount': float(t.amount), 'conditions': t.conditions,
        'status': t.status, 'received_date': t.received_date.isoformat() if t.received_date else None,
        'received_amount': float(t.received_amount) if t.received_amount is not None else None,
        'exchange_rate': float(t.exchange_rate) if t.exchange_rate is not None else None,
        'bank_account_id': t.bank_account_id,
        'journal_entry': ({'id': t.journal_entry.id, 'entry_number': t.journal_entry.entry_number}
                          if t.journal_entry else None),
        'overdue': t.status == 'planned' and t.expected_date < date.today(),
    }


def serialize_category(c):
    return {'id': c.id, 'grant_id': c.grant_id, 'code': c.code, 'name': c.name,
            'budgeted_amount': float(c.budgeted_amount),
            'flexibility_pct': float(c.flexibility_pct) if c.flexibility_pct is not None else None,
            'sort_order': c.sort_order,
            'accounts': [{'id': a.id, 'code': a.code, 'name': a.name} for a in c.accounts]}


def serialize_rule(r):
    return {'id': r.id, 'donor_id': r.donor_id, 'grant_id': r.grant_id, 'account_id': r.account_id,
            'account': {'code': r.account.code, 'name': r.account.name} if r.account else None,
            'rule_type': r.rule_type, 'value': float(r.value) if r.value is not None else None,
            'description': r.description, 'is_active': r.is_active}
