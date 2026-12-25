# Fixed assets API
# backend/api/assets.py - Fixed Assets Management API
from flask import Blueprint, request, jsonify, g
from flask_jwt_extended import jwt_required
from sqlalchemy import or_, func
from datetime import datetime, date
from decimal import Decimal
from models import db, FixedAsset, DepreciationEntry, AssetDepreciationMethod, CostCenter, Project, JournalEntry
from services import depreciation_service as depreciation
from services.posting_service import PostingError
from utils.schemas import use_schema, AssetCreateSchema, AssetUpdateSchema, DepreciationRunSchema
from utils.decorators import check_permission
from utils.query_params import parse_bool
from utils.request_validator import RequestValidator
from services.audit_service import log_audit_trail
from utils.numbering import next_number
from services.financial_calculations import FinancialCalculationService

assets_bp = Blueprint('assets', __name__)
validator = RequestValidator()

def _serialize_asset(asset):
    annual_depreciation = FinancialCalculationService.calculate_depreciation(
        asset, asset.depreciation_method.value
    )
    years_owned = (date.today() - asset.purchase_date).days / 365.25
    return {
        'id': asset.id,
        'asset_number': asset.asset_number,
        'name': asset.name,
        'name_ar': asset.name_ar,
        'description': asset.description,
        'purchase_date': asset.purchase_date.isoformat(),
        'purchase_cost': float(asset.purchase_cost),
        'useful_life_years': asset.useful_life_years,
        'depreciation_method': asset.depreciation_method.value,
        'salvage_value': float(asset.salvage_value or 0),
        'accumulated_depreciation': float(asset.accumulated_depreciation or 0),
        'net_book_value': float(asset.net_book_value),
        'annual_depreciation': float(annual_depreciation),
        'years_owned': round(years_owned, 2),
        'is_active': asset.is_active,
        'asset_account_id': asset.asset_account_id,
        'accumulated_depreciation_account_id': asset.accumulated_depreciation_account_id,
        'depreciation_expense_account_id': asset.depreciation_expense_account_id,
        'cost_center_id': asset.cost_center_id,
        'project_id': asset.project_id,
        'remaining_depreciable': float(depreciation.remaining_depreciable(asset)),
        'created_at': asset.created_at.isoformat() if asset.created_at else None
    }


LEDGER_FIELDS = ('asset_account_id', 'accumulated_depreciation_account_id',
                 'depreciation_expense_account_id', 'cost_center_id', 'project_id')


def _apply_ledger_fields(asset, data):
    """Set the asset's accounts and dimensions from the payload; error message or None."""
    # Only accounts being set are checked: an existing link to an account that
    # was deactivated later does not block unrelated edits.
    error = depreciation.validate_asset_accounts(data.get('asset_account_id'),
                                                 data.get('accumulated_depreciation_account_id'),
                                                 data.get('depreciation_expense_account_id'))
    if error:
        return error
    for field in LEDGER_FIELDS:
        if field in data:
            value = data[field]
            try:
                setattr(asset, field, int(value) if value not in (None, '') else None)
            except (TypeError, ValueError):
                return f'{field} must be an id'
    if asset.cost_center_id and db.session.get(CostCenter, asset.cost_center_id) is None:
        return 'Cost center not found'
    if asset.project_id and db.session.get(Project, asset.project_id) is None:
        return 'Project not found'
    return None


@assets_bp.route('/<int:asset_id>', methods=['GET'])
@check_permission('asset_read')
def get_asset(asset_id):
    asset = db.session.get(FixedAsset, asset_id)
    if asset is None:
        return jsonify({'message': 'Asset not found'}), 404
    return jsonify(_serialize_asset(asset))


@assets_bp.route('', methods=['GET'])
@check_permission('asset_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    search={'type': str},
    is_active={'type': bool},
    asset_category={'type': str}
)
def get_assets():
    """Get list of fixed assets with pagination and filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search')
    is_active = request.args.get('is_active')
    
    query = FixedAsset.query
    
    if search:
        query = query.filter(or_(
            FixedAsset.name.contains(search),
            FixedAsset.asset_number.contains(search),
            FixedAsset.description.contains(search)
        ))
    
    if is_active is not None:
        query = query.filter(FixedAsset.is_active == parse_bool(is_active))
    
    assets = query.order_by(FixedAsset.asset_number).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    assets_data = [_serialize_asset(asset) for asset in assets.items]
    
    return jsonify({
        'assets': assets_data,
        'total': assets.total,
        'pages': assets.pages,
        'current_page': page
    })

@assets_bp.route('', methods=['POST'])
@check_permission('asset_create')
@use_schema(AssetCreateSchema)
def create_asset():
    """Create a new fixed asset"""
    data = request.validated_data

    asset = FixedAsset(
        asset_number=next_number(FixedAsset.asset_number, 'FA', 6),
        name=data['name'],
        name_ar=data.get('name_ar'),
        description=data.get('description'),
        purchase_date=data['purchase_date'],
        purchase_cost=data['purchase_cost'],
        useful_life_years=data['useful_life_years'],
        depreciation_method=AssetDepreciationMethod(data['depreciation_method']),
        salvage_value=data['salvage_value'],
    )
    if asset.salvage_value < 0 or asset.salvage_value >= asset.purchase_cost:
        return jsonify({'message': 'Salvage value must be at least 0 and below the purchase cost'}), 400
    error = _apply_ledger_fields(asset, data)
    if error:
        return jsonify({'message': error}), 400
    
    db.session.add(asset)
    db.session.commit()
    
    log_audit_trail('fixed_assets', asset.id, 'INSERT', new_values={
        'asset_number': asset.asset_number,
        'name': asset.name,
        'purchase_cost': float(asset.purchase_cost)
    })
    
    return jsonify({
        'id': asset.id,
        'asset_number': asset.asset_number,
        'name': asset.name,
        'net_book_value': float(asset.net_book_value),
        'message': 'Asset created successfully'
    }), 201

@assets_bp.route('/<int:asset_id>', methods=['PUT'])
@check_permission('asset_update')
@use_schema(AssetUpdateSchema)
def update_asset(asset_id):
    """Update an existing asset"""
    asset = FixedAsset.query.get_or_404(asset_id)
    
    old_values = {
        'name': asset.name,
        'description': asset.description,
        'useful_life_years': asset.useful_life_years,
        'salvage_value': float(asset.salvage_value)
    }
    
    data = request.validated_data
    
    # Update allowed fields (purchase_cost and depreciation_method should not be changed)
    if 'name' in data:
        asset.name = data['name']
    if 'name_ar' in data:
        asset.name_ar = data['name_ar']
    if 'description' in data:
        asset.description = data['description']
    if 'useful_life_years' in data:
        asset.useful_life_years = data['useful_life_years']
    if 'salvage_value' in data:
        if data['salvage_value'] >= asset.purchase_cost:
            db.session.rollback()
            return jsonify({'message': 'Salvage value must be at least 0 and below the purchase cost'}), 400
        asset.salvage_value = data['salvage_value']
    if 'is_active' in data:
        asset.is_active = data['is_active']
    error = _apply_ledger_fields(asset, data)
    if error:
        db.session.rollback()
        return jsonify({'message': error}), 400
    
    db.session.commit()
    
    new_values = {
        'name': asset.name,
        'description': asset.description,
        'useful_life_years': asset.useful_life_years,
        'salvage_value': float(asset.salvage_value)
    }
    
    log_audit_trail('fixed_assets', asset.id, 'UPDATE', 
                   old_values=old_values, new_values=new_values)
    
    return jsonify({
        'id': asset.id,
        'name': asset.name,
        'net_book_value': float(asset.net_book_value),
        'message': 'Asset updated successfully'
    })

@assets_bp.route('/<int:asset_id>', methods=['DELETE'])
@check_permission('asset_delete')
def delete_asset(asset_id):
    """Delete an asset (soft delete)"""
    asset = FixedAsset.query.get_or_404(asset_id)
    
    # Check if asset has depreciation entries
    if asset.depreciation_entries:
        return jsonify({'message': 'Cannot delete asset with depreciation entries'}), 400
    
    old_values = {
        'asset_number': asset.asset_number,
        'name': asset.name,
        'is_active': asset.is_active
    }
    
    # Soft delete
    asset.is_active = False
    db.session.commit()
    
    log_audit_trail('fixed_assets', asset.id, 'DELETE', old_values=old_values)
    
    return jsonify({'message': 'Asset deleted successfully'})

@assets_bp.route('/<int:asset_id>/depreciation', methods=['GET'])
@check_permission('asset_read')
def get_asset_depreciation(asset_id):
    """Get depreciation history for an asset"""
    asset = FixedAsset.query.get_or_404(asset_id)
    
    depreciation_entries = DepreciationEntry.query.filter_by(
        asset_id=asset_id
    ).order_by(DepreciationEntry.entry_date.desc()).all()
    
    entries_data = []
    for entry in depreciation_entries:
        entries_data.append({
            'id': entry.id,
            'entry_date': entry.entry_date.isoformat(),
            'depreciation_amount': float(entry.depreciation_amount),
            'journal_entry_id': entry.journal_entry_id,
            'notes': entry.notes,
            'created_at': entry.created_at.isoformat()
        })
    
    return jsonify({
        'asset': {
            'id': asset.id,
            'asset_number': asset.asset_number,
            'name': asset.name,
            'purchase_cost': float(asset.purchase_cost),
            'accumulated_depreciation': float(asset.accumulated_depreciation),
            'net_book_value': float(asset.net_book_value)
        },
        'depreciation_entries': entries_data,
        'total_entries': len(entries_data)
    })

@assets_bp.route('/<int:asset_id>/calculate-depreciation', methods=['POST'])
@check_permission('asset_read')
def calculate_depreciation(asset_id):
    """Calculate depreciation for an asset"""
    asset = FixedAsset.query.get_or_404(asset_id)
    data = request.get_json()
    
    periods = data.get('periods', 12)  # Default to 12 months
    
    # Calculate depreciation
    monthly_depreciation = FinancialCalculationService.calculate_depreciation(
        asset, asset.depreciation_method.value, periods
    )
    
    annual_depreciation = FinancialCalculationService.calculate_depreciation(
        asset, asset.depreciation_method.value
    )
    
    # Calculate remaining depreciable amount
    depreciable_amount = asset.purchase_cost - asset.salvage_value
    remaining_depreciable = depreciable_amount - asset.accumulated_depreciation
    
    return jsonify({
        'asset_id': asset.id,
        'asset_name': asset.name,
        'calculation_method': asset.depreciation_method.value,
        'monthly_depreciation': float(monthly_depreciation / periods if periods > 0 else 0),
        'annual_depreciation': float(annual_depreciation),
        'periods_calculated': periods,
        'total_depreciation_for_period': float(monthly_depreciation),
        'remaining_depreciable_amount': float(remaining_depreciable),
        'calculated_at': datetime.utcnow().isoformat()
    })

@assets_bp.route('/summary', methods=['GET'])
@check_permission('asset_read')
def get_assets_summary():
    """Get summary statistics for all assets"""
    # Total assets value
    total_cost = db.session.query(func.sum(FixedAsset.purchase_cost)).filter_by(is_active=True).scalar() or 0
    total_accumulated_depreciation = db.session.query(func.sum(FixedAsset.accumulated_depreciation)).filter_by(is_active=True).scalar() or 0
    total_net_book_value = total_cost - total_accumulated_depreciation
    
    # Count by depreciation method
    method_counts = db.session.query(
        FixedAsset.depreciation_method,
        func.count(FixedAsset.id)
    ).filter_by(is_active=True).group_by(FixedAsset.depreciation_method).all()
    
    # Assets by age ranges
    current_date = date.today()
    age_ranges = {
        'less_than_1_year': 0,
        '1_to_3_years': 0,
        '3_to_5_years': 0,
        'more_than_5_years': 0
    }
    
    assets = FixedAsset.query.filter_by(is_active=True).all()
    for asset in assets:
        years_old = (current_date - asset.purchase_date).days / 365.25
        if years_old < 1:
            age_ranges['less_than_1_year'] += 1
        elif years_old < 3:
            age_ranges['1_to_3_years'] += 1
        elif years_old < 5:
            age_ranges['3_to_5_years'] += 1
        else:
            age_ranges['more_than_5_years'] += 1
    
    return jsonify({
        'total_assets': len(assets),
        'total_purchase_cost': float(total_cost),
        'total_accumulated_depreciation': float(total_accumulated_depreciation),
        'total_net_book_value': float(total_net_book_value),
        'depreciation_rate': (float(total_accumulated_depreciation) / float(total_cost) * 100) if total_cost > 0 else 0,
        'assets_by_method': {method.value: count for method, count in method_counts},
        'assets_by_age': age_ranges,
        'generated_at': datetime.utcnow().isoformat()
    })


# ---------------------------------------------------------------------------
# Monthly depreciation into the ledger (G21)
# ---------------------------------------------------------------------------

def _period_arg(value):
    return depreciation.parse_period(value) if value else depreciation.previous_month_end()


@assets_bp.route('/depreciation/preview', methods=['GET'])
@check_permission('asset_read')
def preview_depreciation():
    """What a run for ?period=YYYY-MM (default: last month) would charge."""
    try:
        period_end = _period_arg(request.args.get('period'))
    except PostingError as exc:
        return jsonify({'message': exc.message}), exc.status
    rows = depreciation.preview(period_end)
    return jsonify({'period_end': period_end.isoformat(), 'assets': rows,
                    'total': round(sum(r['amount'] for r in rows if r['status'] == 'due'), 2)})


@assets_bp.route('/depreciation/run', methods=['POST'])
@check_permission('asset_update')
@use_schema(DepreciationRunSchema)
def run_depreciation():
    """Charge the month's depreciation (idempotent; see services/depreciation_service.py).

    The entry is posted or left submitted for approval according to the
    organization's auto_post_depreciation setting.
    """
    data = request.validated_data
    try:
        period_end = _period_arg(data.get('period'))
        if period_end > depreciation.month_end(date.today().year, date.today().month):
            return jsonify({'message': 'Depreciation cannot be charged for a future month'}), 400
        result = depreciation.run(period_end, g.current_user)
    except PostingError as exc:
        return jsonify({'message': exc.message}), exc.status
    return jsonify(result), (201 if result['entry_id'] else 200)


@assets_bp.route('/depreciation/entries/<int:entry_id>', methods=['DELETE'])
@check_permission('asset_update')
def discard_depreciation_entry(entry_id):
    """Discard an unposted depreciation entry and undo its charges, so the month can be re-run."""
    entry = db.session.get(JournalEntry, entry_id)
    if entry is None or entry.source != depreciation.SOURCE:
        return jsonify({'message': 'Depreciation entry not found'}), 404
    if entry.is_posted:
        return jsonify({'message': 'Posted depreciation cannot be discarded; reverse the entry instead'}), 409
    depreciation.release_entry(entry)
    log_audit_trail('journal_entries', entry.id, 'DELETE',
                    old_values={'entry_number': entry.entry_number, 'source': entry.source,
                                'status': entry.status}, commit=False)
    db.session.delete(entry)
    db.session.commit()
    return jsonify({'message': 'Depreciation entry discarded'})
