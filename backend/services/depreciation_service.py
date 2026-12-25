# backend/services/depreciation_service.py
"""Monthly depreciation of fixed assets into the ledger (G21).

- One run covers one month and produces one journal entry, dated the last
  day of the month, with a debit to each asset's depreciation expense account
  and a credit to its accumulated depreciation account (the asset's own
  accounts, else the organization defaults 5500 / 1220).
- The charge is capped: an asset is never depreciated below its salvage
  value, and the last charge is whatever is left.
- Runs are idempotent: an asset is charged at most once per month (a unique
  constraint on depreciation_entries backs this), so a retried or duplicated
  job does nothing the second time.
- Posting is controlled by OrganizationSettings.auto_post_depreciation: off
  (the default), the entry is left *submitted* for review and approval like
  any other entry; on, it is posted at once. Either way every posting check
  (balanced lines, open period, active accounts) has passed.
- Deleting the (draft) depreciation entry undoes its charges, so the month
  can be run again.
"""
import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.exc import IntegrityError

from models import (db, Account, AccountType, DepreciationEntry, FixedAsset,
                    AssetDepreciationMethod)
from services import posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError

CENT = Decimal('0.01')
SOURCE = 'depreciation'


def _money(value):
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def month_end(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_period(value):
    """'YYYY-MM' -> the month's last day."""
    try:
        year, month = (int(part) for part in str(value).split('-')[:2])
        return month_end(year, month)
    except (TypeError, ValueError):
        raise PostingError('period must be YYYY-MM', 400)


def previous_month_end(today=None):
    today = today or date.today()
    year, month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return month_end(year, month)


def remaining_depreciable(asset):
    return max(_money(asset.purchase_cost) - _money(asset.salvage_value)
               - _money(asset.accumulated_depreciation), Decimal('0'))


def monthly_charge(asset, period_end):
    """What the asset should be charged for the month ending period_end."""
    if not asset.is_active or asset.purchase_date is None or asset.purchase_date > period_end:
        return Decimal('0')
    life_months = (asset.useful_life_years or 0) * 12
    remaining = remaining_depreciable(asset)
    if life_months <= 0 or remaining <= 0:
        return Decimal('0')
    if asset.depreciation_method == AssetDepreciationMethod.DECLINING_BALANCE:
        book_value = _money(asset.purchase_cost) - _money(asset.accumulated_depreciation)
        amount = book_value * Decimal(2) / Decimal(life_months)
    else:
        amount = (_money(asset.purchase_cost) - _money(asset.salvage_value)) / Decimal(life_months)
    return min(_money(amount), remaining)


def _settings_account(attribute, default):
    settings = posting.organization_settings()
    code = getattr(settings, attribute, None) or default
    return Account.query.filter_by(code=code).first()


def accounts_for(asset):
    """(expense account, accumulated depreciation account) or raise PostingError."""
    expense = asset.depreciation_expense_account or _settings_account('depreciation_expense_account_code', '5500')
    accumulated = (asset.accumulated_depreciation_account
                   or _settings_account('accumulated_depreciation_account_code', '1220'))
    if expense is None or expense.account_type != AccountType.EXPENSE:
        raise PostingError(f'Asset {asset.asset_number}: no depreciation expense account '
                           '(set one on the asset or in the organization settings)', 409)
    if accumulated is None or accumulated.account_type != AccountType.ASSET:
        raise PostingError(f'Asset {asset.asset_number}: no accumulated depreciation account '
                           '(set one on the asset or in the organization settings)', 409)
    return expense, accumulated


def validate_asset_accounts(asset_account_id=None, accumulated_id=None, expense_id=None):
    """Check account ids given for an asset; returns an error message or None."""
    checks = ((asset_account_id, AccountType.ASSET, 'asset account'),
              (accumulated_id, AccountType.ASSET, 'accumulated depreciation account'),
              (expense_id, AccountType.EXPENSE, 'depreciation expense account'))
    for account_id, expected, label in checks:
        if account_id in (None, ''):
            continue
        account = db.session.get(Account, int(account_id))
        if account is None or not account.is_active:
            return f'The {label} does not exist or is inactive'
        if account.account_type != expected:
            return f'The {label} must be an {expected.value} account'
        if not account.is_postable:
            return f'The {label} must be a postable (non-header) account'
    return None


def _charged(asset_id, period_end):
    return DepreciationEntry.query.filter_by(asset_id=asset_id, entry_date=period_end).first()


def preview(period_end):
    """Per active asset: the charge for the month, or why there is none."""
    rows = []
    for asset in FixedAsset.query.filter_by(is_active=True).order_by(FixedAsset.asset_number).all():
        row = {'asset_id': asset.id, 'asset_number': asset.asset_number, 'name': asset.name,
               'amount': 0.0, 'status': 'due', 'message': None}
        if _charged(asset.id, period_end):
            row.update(status='already_charged')
        else:
            amount = monthly_charge(asset, period_end)
            row['amount'] = float(amount)
            if amount <= 0:
                row.update(status='nothing_due')
            else:
                try:
                    accounts_for(asset)
                except PostingError as exc:
                    row.update(status='blocked', message=exc.message)
        rows.append(row)
    return rows


def run(period_end, user, post=None):
    """Charge every due asset for the month; returns a summary (commits).

    Assets without usable accounts are reported and skipped; they do not stop
    the others. Raises PostingError when the period is closed/locked.
    """
    settings = posting.organization_settings()
    if post is None:
        post = bool(getattr(settings, 'auto_post_depreciation', False))
    lines, charges, skipped = [], [], []
    for asset in FixedAsset.query.filter_by(is_active=True).order_by(FixedAsset.asset_number).all():
        if _charged(asset.id, period_end):
            continue
        amount = monthly_charge(asset, period_end)
        if amount <= 0:
            continue
        try:
            expense, accumulated = accounts_for(asset)
        except PostingError as exc:
            skipped.append({'asset_number': asset.asset_number, 'message': exc.message})
            continue
        label = f'Depreciation {asset.asset_number} {period_end:%Y-%m}'
        dims = {'cost_center_id': asset.cost_center_id, 'project_id': asset.project_id}
        lines.append({'account_id': expense.id, 'debit_amount': amount, 'credit_amount': 0,
                      'description': label, **dims})
        lines.append({'account_id': accumulated.id, 'debit_amount': 0, 'credit_amount': amount,
                      'description': label, **dims})
        charges.append((asset, amount))

    result = {'period_end': period_end.isoformat(), 'entry_id': None, 'entry_number': None,
              'posted': False, 'assets_charged': len(charges),
              'total': float(sum((a for _, a in charges), Decimal('0'))), 'skipped': skipped}
    if not charges:
        return result

    try:
        entry = posting.create_system_entry(
            period_end, f'Depreciation for {period_end:%Y-%m}', lines, user, source=SOURCE,
            reference_number=f'DEP:{period_end:%Y-%m}', commit=False, post=post)
        for asset, amount in charges:
            db.session.add(DepreciationEntry(asset_id=asset.id, entry_date=period_end,
                                             depreciation_amount=amount, journal_entry_id=entry.id,
                                             notes=f'Monthly depreciation {period_end:%Y-%m}'))
            asset.accumulated_depreciation = _money(asset.accumulated_depreciation) + amount
        log_audit_trail('fixed_assets', 0, 'DEPRECIATION_RUN',
                        new_values={'period_end': period_end.isoformat(), 'entry': entry.entry_number,
                                    'assets': len(charges), 'total': str(result['total']),
                                    'posted': post},
                        user_id=user.id, commit=False)
        db.session.commit()
    except IntegrityError:
        # Another run charged the same month at the same time: nothing to do
        db.session.rollback()
        result.update(assets_charged=0, total=0.0, concurrent_run=True)
        return result
    except Exception:
        db.session.rollback()
        raise
    result.update(entry_id=entry.id, entry_number=entry.entry_number, posted=bool(entry.is_posted))
    return result


def release_entry(entry):
    """Undo the charges recorded by a draft depreciation entry being deleted."""
    for record in DepreciationEntry.query.filter_by(journal_entry_id=entry.id).all():
        asset = record.asset
        asset.accumulated_depreciation = max(
            _money(asset.accumulated_depreciation) - _money(record.depreciation_amount), Decimal('0'))
        db.session.delete(record)
