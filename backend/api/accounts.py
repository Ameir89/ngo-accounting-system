# Chart of accounts API

# backend/api/accounts.py
from flask import Blueprint, request, jsonify, g
from flask_jwt_extended import jwt_required, get_jwt_identity
from sqlalchemy import or_
from models import db, Account, AccountType, User
from utils.decorators import check_permission
from services.audit_service import log_audit_trail
from utils import account_rules
from utils.query_params import parse_bool

accounts_bp = Blueprint('accounts', __name__)

CLASSIFICATION_FIELDS = ('normal_balance', 'is_contra', 'statement_classification', 'functional_class',
                         'is_postable')
_TYPE_SECTION = {AccountType.ASSET: 'assets', AccountType.LIABILITY: 'liabilities',
                 AccountType.EQUITY: 'net_assets'}


def _classification_values(data, account_type):
    """Validated G03 classification fields present in `data` -> (values, error)."""
    values = {}
    if 'normal_balance' in data:
        value = data['normal_balance'] or None
        if value not in (None, account_rules.DEBIT, account_rules.CREDIT):
            return None, "normal_balance must be 'debit', 'credit' or empty"
        values['normal_balance'] = value
    for flag in ('is_contra', 'is_postable'):
        if flag in data:
            values[flag] = parse_bool(data[flag])
    if 'statement_classification' in data:
        value = data['statement_classification'] or None
        if value is not None:
            if value not in account_rules.CLASSIFICATIONS:
                return None, f"statement_classification must be one of {', '.join(account_rules.CLASSIFICATIONS)}"
            expected = _TYPE_SECTION.get(account_type)
            fits = (account_rules.SECTION.get(value) == expected) if expected else (value == account_type.value)
            if not fits:
                return None, f'statement_classification {value} does not fit a {account_type.value} account'
        values['statement_classification'] = value
    if 'functional_class' in data:
        value = data['functional_class'] or None
        if value is not None:
            if account_type != AccountType.EXPENSE:
                return None, 'functional_class applies to expense accounts only'
            if value not in account_rules.FUNCTIONAL_CLASSES:
                return None, f"functional_class must be one of {', '.join(account_rules.FUNCTIONAL_CLASSES)}"
        values['functional_class'] = value
    return values, None

def _serialize_account(account):
    return {
        'id': account.id,
        'code': account.code,
        'name': account.name,
        'name_ar': account.name_ar,
        'account_type': account.account_type.value,
        'parent_id': account.parent_id,
        'parent_name': account.parent.name if account.parent else None,
        'level': account.level,
        'is_active': account.is_active,
        'children_count': len(account.children),
        'description': account.description,
        'created_at': account.created_at.isoformat() if account.created_at else None,
        # G03: stored values and the effective ones (inherited / derived)
        'is_contra': bool(account.is_contra),
        'is_postable': bool(account.is_postable),
        'normal_balance': account.normal_balance,
        'statement_classification': account.statement_classification,
        'functional_class': account.functional_class,
        'effective_normal_balance': account_rules.normal_balance(account),
        'effective_classification': account_rules.statement_classification(account),
        'effective_functional_class': account_rules.functional_class(account),
    }


@accounts_bp.route('/<int:account_id>', methods=['GET'])
@check_permission('account_read')
def get_account(account_id):
    account = db.session.get(Account, account_id)
    if account is None:
        return jsonify({'message': 'Account not found'}), 404
    return jsonify(_serialize_account(account))


@accounts_bp.route('', methods=['GET'])
@check_permission('account_read')
def get_accounts():
    """Get list of accounts with pagination and filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    account_type = request.args.get('type')
    search = request.args.get('search')
    
    query = Account.query
    # filter by account_type only if provided
    if account_type:
        account_type_upper = account_type.upper()
        if account_type_upper:
            query = query.filter(Account.account_type == account_type_upper)
        else:
            return jsonify({'message': f'Invalid account_type: {account_type}'}), 400
    # if account_type:
    #     query = query.filter(Account.account_type == account_type)
    
    if search:
        query = query.filter(or_(
            Account.name.contains(search),
            Account.code.contains(search),
            Account.name_ar.contains(search)
        ))
    
    accounts = query.order_by(Account.code).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    accounts_data = [_serialize_account(account) for account in accounts.items]
    
    return jsonify({
        'accounts': accounts_data,
        'total': accounts.total,
        'pages': accounts.pages,
        'current_page': page
    })

@accounts_bp.route('', methods=['POST'])
@check_permission('account_create')
def create_account():
    """Create a new account"""
    data = request.get_json()
    
    # Validate required fields
    if not data.get('code') or not data.get('name') or not data.get('account_type'):
        return jsonify({'message': 'Code, name, and account_type are required'}), 400
    
    # Check if account code already exists
    if Account.query.filter_by(code=data['code']).first():
        return jsonify({'message': 'Account code already exists'}), 400
    
    # Validate account type
    try:
        account_type = AccountType(data['account_type'])
    except ValueError:
        return jsonify({'message': 'Invalid account type'}), 400
    
    # Calculate level based on parent
    level = 0
    if data.get('parent_id'):
        parent = Account.query.get(data['parent_id'])
        if parent:
            level = parent.level + 1
        else:
            return jsonify({'message': 'Parent account not found'}), 400
    
    classification, error = _classification_values(data, account_type)
    if error:
        return jsonify({'message': error}), 400

    account = Account(
        code=data['code'],
        name=data['name'],
        name_ar=data.get('name_ar'),
        account_type=account_type,
        parent_id=data.get('parent_id'),
        level=level,
        description=data.get('description'),
        **classification
    )
    
    db.session.add(account)
    db.session.commit()
    
    log_audit_trail('accounts', account.id, 'INSERT', new_values={
        'code': account.code,
        'name': account.name,
        'account_type': account.account_type.value
    })
    
    body = _serialize_account(account)
    body['message'] = 'Account created successfully'
    return jsonify(body), 201

@accounts_bp.route('/<int:account_id>', methods=['PUT'])
@check_permission('account_update')
def update_account(account_id):
    """Update an existing account"""
    account = Account.query.get_or_404(account_id)
    old_values = {
        'name': account.name,
        'name_ar': account.name_ar,
        'description': account.description,
        'is_active': account.is_active,
        **{field: getattr(account, field) for field in CLASSIFICATION_FIELDS},
    }
    
    data = request.get_json(silent=True) or {}
    classification, error = _classification_values(data, account.account_type)
    if error:
        return jsonify({'message': error}), 400
    for field, value in classification.items():
        setattr(account, field, value)
    
    # Update fields
    if 'name' in data:
        account.name = data['name']
    if 'name_ar' in data:
        account.name_ar = data['name_ar']
    if 'description' in data:
        account.description = data['description']
    if 'is_active' in data:
        account.is_active = data['is_active']
    
    db.session.commit()
    
    new_values = {
        'name': account.name,
        'name_ar': account.name_ar,
        'description': account.description,
        'is_active': account.is_active,
        **{field: getattr(account, field) for field in CLASSIFICATION_FIELDS},
    }
    
    log_audit_trail('accounts', account.id, 'UPDATE', old_values=old_values, new_values=new_values)
    
    body = _serialize_account(account)
    body['message'] = 'Account updated successfully'
    return jsonify(body)

@accounts_bp.route('/<int:account_id>', methods=['DELETE'])
@check_permission('account_delete')
def delete_account(account_id):
    """Delete an account (soft delete)"""
    account = Account.query.get_or_404(account_id)
    
    # Check if account has children
    if account.children:
        return jsonify({'message': 'Cannot delete account with child accounts'}), 400
    
    # Check if account has journal entries
    if account.journal_entry_lines:
        return jsonify({'message': 'Cannot delete account with journal entries'}), 400
    
    old_values = {
        'code': account.code,
        'name': account.name,
        'is_active': account.is_active
    }
    
    # Soft delete
    account.is_active = False
    db.session.commit()
    
    log_audit_trail('accounts', account.id, 'DELETE', old_values=old_values)
    
    return jsonify({'message': 'Account deleted successfully'})

@accounts_bp.route('/hierarchy', methods=['GET'])
@check_permission('account_read')
def get_accounts_hierarchy():
    """Get accounts in hierarchical structure"""
    def build_hierarchy(parent_id=None):
        accounts = Account.query.filter_by(parent_id=parent_id, is_active=True).order_by(Account.code).all()
        result = []
        for account in accounts:
            account_data = {
                'id': account.id,
                'code': account.code,
                'name': account.name,
                'name_ar': account.name_ar,
                'account_type': account.account_type.value,
                'level': account.level,
                'children': build_hierarchy(account.id)
            }
            result.append(account_data)
        return result
    
    hierarchy = build_hierarchy()
    return jsonify(hierarchy)