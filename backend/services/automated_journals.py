# Automated entries
# backend/services/automated_journals.py
"""Monthly depreciation entries, posted through the posting service.

Each asset gets one entry per month: Dr Depreciation Expense (5500),
Cr Accumulated Depreciation (1220, a contra asset). The amount never takes
the asset below its salvage value. The month must be in an open period;
an asset whose month is closed is skipped and reported.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import extract

from models import db, Account, DepreciationEntry, FixedAsset, Role, User
from services import posting_service as posting
from services.financial_calculations import FinancialCalculationService
from services.posting_service import PostingError

DEPRECIATION_EXPENSE_CODE = '5500'
ACCUMULATED_DEPRECIATION_CODE = '1220'


def _account(code, name_fragment):
    return (Account.query.filter_by(code=code).first()
            or Account.query.filter(Account.name.contains(name_fragment)).first())


def _system_user():
    """The user automated jobs act as: the first active administrator."""
    admin_role = Role.query.filter_by(name='Administrator').first()
    query = User.query.filter_by(is_active=True)
    if admin_role:
        query = query.filter_by(role_id=admin_role.id)
    return query.order_by(User.id).first()


class AutomatedJournalService:
    @staticmethod
    def create_depreciation_entries(as_of_date=None, user=None):
        """Create and post this month's depreciation entries. Returns the created rows."""
        as_of_date = as_of_date or date.today()
        user = user or _system_user()
        if user is None:
            raise PostingError('No active administrator to run depreciation as')

        expense_account = _account(DEPRECIATION_EXPENSE_CODE, 'Depreciation Expense')
        accumulated_account = _account(ACCUMULATED_DEPRECIATION_CODE, 'Accumulated Depreciation')
        if not expense_account or not accumulated_account:
            raise PostingError('Depreciation accounts (5500 / 1220) are not set up', 409)

        created = []
        for asset in FixedAsset.query.filter_by(is_active=True).all():
            already = DepreciationEntry.query.filter(
                DepreciationEntry.asset_id == asset.id,
                extract('year', DepreciationEntry.entry_date) == as_of_date.year,
                extract('month', DepreciationEntry.entry_date) == as_of_date.month
            ).first()
            if already:
                continue

            amount = posting.money(FinancialCalculationService.calculate_depreciation(
                asset, asset.depreciation_method.value, 1))
            remaining = posting.money(Decimal(str(asset.purchase_cost or 0))
                                      - Decimal(str(asset.salvage_value or 0))
                                      - Decimal(str(asset.accumulated_depreciation or 0)))
            amount = min(amount, remaining)
            if amount <= 0:
                continue

            try:
                entry = posting.create_system_entry(
                    as_of_date, f"Monthly depreciation for {asset.name}",
                    [{'account_id': expense_account.id, 'debit_amount': amount, 'credit_amount': 0,
                      'description': f"Depreciation expense - {asset.name}",
                      'cost_center_id': getattr(asset, 'cost_center_id', None),
                      'project_id': getattr(asset, 'project_id', None)},
                     {'account_id': accumulated_account.id, 'debit_amount': 0, 'credit_amount': amount,
                      'description': f"Accumulated depreciation - {asset.name}"}],
                    user, source='depreciation',
                    reference_number=f"DEP:{asset.id}:{as_of_date.strftime('%Y%m')}", commit=False)
            except PostingError as error:
                db.session.rollback()
                created.append({'asset_id': asset.id, 'asset_name': asset.name, 'skipped': error.message})
                continue

            db.session.add(DepreciationEntry(asset_id=asset.id, entry_date=as_of_date,
                                             depreciation_amount=amount, journal_entry_id=entry.id))
            asset.accumulated_depreciation = (asset.accumulated_depreciation or 0) + amount
            db.session.commit()
            created.append({
                'asset_id': asset.id,
                'asset_name': asset.name,
                'depreciation_amount': float(amount),
                'journal_entry_id': entry.id,
                'entry_number': entry.entry_number,
            })
        return created
