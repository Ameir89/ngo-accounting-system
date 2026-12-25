# backend/services/fx_service.py
"""Foreign-currency revaluation (G16).

For every asset or liability account that holds amounts in a foreign
currency, the base-currency value carried in the books is compared with the
foreign balance at the revaluation rate:

    foreign balance  = SUM(debit - credit) of lines in entries of that currency
    carried value    = SUM(base_debit - base_credit) of the same lines
    revalued value   = foreign balance x rate
    difference       = revalued value - carried value

One posted entry per currency books the differences: the account line has
no transaction amount (the foreign balance does not change) and a base
amount equal to the difference; the offset goes to the FX gain or FX loss
account of the organization settings (4400 / 5600 by default).

The revaluation is unrealized. It is not reversed automatically; run it at
each period end so the carried value follows the rate.
"""
from decimal import Decimal

from sqlalchemy import func

from models import db, Account, AccountType, Currency, JournalEntry, JournalEntryLine
from services import posting_service as posting
from services.posting_service import PostingError


def foreign_balances(as_of_date, currency):
    rows = db.session.query(
        Account.id, Account.code,
        func.coalesce(func.sum(JournalEntryLine.debit_amount - JournalEntryLine.credit_amount), 0).label('foreign'),
        func.coalesce(func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit), 0).label('carried'),
    ).join(JournalEntryLine, JournalEntryLine.account_id == Account.id
    ).join(JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(
        JournalEntry.is_posted.is_(True),
        JournalEntry.entry_date <= as_of_date,
        JournalEntry.currency_id == currency.id,
        Account.account_type.in_([AccountType.ASSET, AccountType.LIABILITY]),
    ).group_by(Account.id, Account.code).order_by(Account.code).all()
    return rows


def revaluation_lines(as_of_date, currency, rate):
    settings = posting.organization_settings()
    gain = posting.account_by_code(settings.fx_gain_account_code if settings else '4400')
    loss = posting.account_by_code(settings.fx_loss_account_code if settings else '5600')
    if gain is None or loss is None:
        raise PostingError('FX gain/loss accounts are not set up (organization settings '
                           'fx_gain_account_code / fx_loss_account_code)', 409)

    lines, details, net = [], [], Decimal('0')
    for row in foreign_balances(as_of_date, currency):
        foreign = posting.money(row.foreign)
        carried = posting.money(row.carried)
        revalued = posting.money(foreign * rate)
        difference = revalued - carried
        details.append({'account_id': row.id, 'account_code': row.code, 'foreign_balance': float(foreign),
                        'carried_base': float(carried), 'revalued_base': float(revalued),
                        'difference': float(difference)})
        if difference == 0:
            continue
        lines.append({'account_id': row.id, 'debit_amount': 0, 'credit_amount': 0,
                      'base_debit': difference if difference > 0 else 0,
                      'base_credit': -difference if difference < 0 else 0,
                      'description': f'FX revaluation {currency.code} @ {rate}'})
        net += difference
    if net > 0:
        lines.append({'account_id': gain.id, 'debit_amount': 0, 'credit_amount': 0,
                      'base_debit': 0, 'base_credit': net, 'description': f'Unrealized FX gain {currency.code}'})
    elif net < 0:
        lines.append({'account_id': loss.id, 'debit_amount': 0, 'credit_amount': 0,
                      'base_debit': -net, 'base_credit': 0, 'description': f'Unrealized FX loss {currency.code}'})
    return lines, details, net


def revalue(as_of_date, user, rates=None, dry_run=False):
    """Revalue every foreign currency. rates: {currency_code: rate} overrides the stored rates."""
    rates = rates or {}
    results = []
    base = posting.base_currency()
    for currency in Currency.query.filter(Currency.is_active.is_(True)).order_by(Currency.code).all():
        if base is not None and currency.id == base.id:
            continue
        if currency.code in rates:
            rate = Decimal(str(rates[currency.code]))
        else:
            rate = posting.rate_for(currency, as_of_date)
        if not foreign_balances(as_of_date, currency):
            continue
        if rate is None or rate <= 0:
            raise PostingError(f'No exchange rate for {currency.code} on or before {as_of_date.isoformat()}', 409)
        lines, details, net = revaluation_lines(as_of_date, currency, rate)
        entry = None
        if lines and not dry_run:
            entry = posting.create_system_entry(
                as_of_date, f'FX revaluation {currency.code} as of {as_of_date.isoformat()} @ {rate}',
                lines, user, source='revaluation',
                reference_number=f'FXREV:{currency.code}:{as_of_date.isoformat()}',
                currency=currency, exchange_rate=rate, commit=False)
        results.append({'currency': currency.code, 'rate': float(rate), 'net_difference': float(net),
                        'accounts': details,
                        'entry': {'id': entry.id, 'entry_number': entry.entry_number} if entry else None})
    return results
