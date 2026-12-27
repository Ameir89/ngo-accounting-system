# backend/api/grant_management.py
"""Advanced grant management endpoints (G22), under /api/v1/grants.

Terms        PUT  /<id>/terms
Tranches     GET/POST /<id>/tranches, PUT /tranches/<tid>,
             POST /tranches/<tid>/receive, POST /tranches/<tid>/cancel
Recognition  POST /<id>/recognize (on_award grants)
Categories   GET/POST /<id>/categories, PUT/DELETE /categories/<cid>
Rules        GET/POST /<id>/rules, GET/POST /donor-rules, PUT/DELETE /rules/<rid>
Release      POST /<id>/release, POST /release (all open grants)
Reporting    GET /<id>/financial-report (?as_of=, ?format=csv)
Closeout     GET /<id>/closeout-preview, POST /<id>/closeout
"""
import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, Response, g, jsonify, request

from models import (db, Account, AccountType, BankAccount, CostEligibilityRule, Donor, Grant, GrantBudgetCategory,
                    GrantTranche)
from services import grant_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from services.scope_service import require_grant_visible
from utils.decorators import check_permission
from utils.query_params import parse_bool, parse_date

grant_management_bp = Blueprint('grant_management', __name__)


class BadRequest(ValueError):
    pass


def _error(error):
    if isinstance(error, PostingError):
        return jsonify({'message': error.message}), error.status
    return jsonify({'message': str(error)}), 400


def _date(value, field, required=True):
    if value in (None, ''):
        if required:
            raise BadRequest(f'{field} is required (YYYY-MM-DD)')
        return None
    try:
        return parse_date(str(value))
    except ValueError:
        raise BadRequest(f'{field} must use YYYY-MM-DD')


def _decimal(value, field, required=True, minimum=None):
    if value in (None, ''):
        if required:
            raise BadRequest(f'{field} is required')
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BadRequest(f'{field} must be a number')
    if minimum is not None and number < minimum:
        raise BadRequest(f'{field} must be at least {minimum}')
    return number


def _grant(grant_id):
    grant = db.session.get(Grant, grant_id)
    if grant is None:
        return None
    require_grant_visible(grant)
    return grant


def _not_found(what='Grant'):
    return jsonify({'message': f'{what} not found'}), 404


def _open(grant):
    if grant_service.is_closed(grant):
        raise PostingError(f'Grant {grant.grant_number} is closed', 409)


def _entry(entry):
    return {'id': entry.id, 'entry_number': entry.entry_number} if entry else None


# --------------------------------------------------------------------------- terms
def _terms(grant):
    return {
        'grant_id': grant.id, 'revenue_recognition': grant.revenue_recognition,
        'revenue_account_id': grant.revenue_account_id, 'cost_share_amount': float(grant.cost_share_amount or 0),
        'flexibility_pct': float(grant.flexibility_pct), 'recognized': bool(grant.recognition_entry_id),
        'closed': grant_service.is_closed(grant),
        'closed_at': grant.closed_at.isoformat() if grant.closed_at else None,
        'closeout_treatment': grant.closeout_treatment, 'closeout_notes': grant.closeout_notes,
        'received_total': float(grant_service.received_total(grant)),
    }


@grant_management_bp.route('/<int:grant_id>/terms', methods=['GET'])
@check_permission('grant_read')
def get_terms(grant_id):
    grant = _grant(grant_id)
    return jsonify(_terms(grant)) if grant else _not_found()


@grant_management_bp.route('/<int:grant_id>/terms', methods=['PUT'])
@check_permission('grant_update')
def update_terms(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        _open(grant)
        if 'revenue_recognition' in data:
            value = data['revenue_recognition']
            if value not in ('on_receipt', 'on_award'):
                raise BadRequest("revenue_recognition must be 'on_receipt' or 'on_award'")
            if value != grant.revenue_recognition and (
                    grant.recognition_entry_id or any(t.status == 'received' for t in grant.tranches)):
                raise PostingError('Revenue recognition cannot change once funds are recorded', 409)
            grant.revenue_recognition = value
        if 'revenue_account_id' in data:
            if data['revenue_account_id'] in (None, ''):
                grant.revenue_account_id = None
            else:
                account = db.session.get(Account, int(data['revenue_account_id']))
                if account is None or account.account_type != AccountType.REVENUE:
                    raise BadRequest('revenue_account_id must be a revenue account')
                grant.revenue_account_id = account.id
        if 'cost_share_amount' in data:
            grant.cost_share_amount = _decimal(data['cost_share_amount'], 'cost_share_amount', minimum=0)
        if 'flexibility_pct' in data:
            grant.flexibility_pct = _decimal(data['flexibility_pct'], 'flexibility_pct', minimum=0)
    except (BadRequest, PostingError) as error:
        return _error(error)
    log_audit_trail('grants', grant.id, 'UPDATE', new_values=_terms(grant), commit=False)
    db.session.commit()
    return jsonify(_terms(grant))


# --------------------------------------------------------------------------- tranches
@grant_management_bp.route('/<int:grant_id>/tranches', methods=['GET'])
@check_permission('grant_read')
def list_tranches(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    return jsonify({'tranches': [grant_service.serialize_tranche(t) for t in grant.tranches],
                    'received_total': float(grant_service.received_total(grant)),
                    'grant_amount': float(grant.amount), 'currency': grant.currency.code})


@grant_management_bp.route('/<int:grant_id>/tranches', methods=['POST'])
@check_permission('grant_update')
def create_tranche(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        _open(grant)
        amount = _decimal(data.get('amount'), 'amount', minimum=Decimal('0.01'))
        expected = _date(data.get('expected_date'), 'expected_date')
        scheduled = sum((Decimal(str(t.amount)) for t in grant.tranches if t.status != 'cancelled'), Decimal('0'))
        if scheduled + amount > Decimal(str(grant.amount)):
            raise BadRequest(f'Tranches would exceed the grant amount ({grant.amount})')
    except (BadRequest, PostingError) as error:
        return _error(error)
    number = max([t.tranche_number for t in grant.tranches] or [0]) + 1
    tranche = GrantTranche(grant_id=grant.id, tranche_number=number, amount=amount, expected_date=expected,
                           description=(data.get('description') or '')[:200] or None,
                           conditions=data.get('conditions'))
    db.session.add(tranche)
    db.session.flush()
    log_audit_trail('grant_tranches', tranche.id, 'INSERT', new_values=grant_service.serialize_tranche(tranche),
                    commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_tranche(tranche)), 201


@grant_management_bp.route('/tranches/<int:tranche_id>', methods=['PUT'])
@check_permission('grant_update')
def update_tranche(tranche_id):
    tranche = db.session.get(GrantTranche, tranche_id)
    if tranche is None or _grant(tranche.grant_id) is None:
        return _not_found('Tranche')
    data = request.get_json(silent=True) or {}
    try:
        if tranche.status != 'planned':
            raise PostingError(f'Only planned tranches can be changed; this one is {tranche.status}', 409)
        if 'amount' in data:
            amount = _decimal(data['amount'], 'amount', minimum=Decimal('0.01'))
            others = sum((Decimal(str(t.amount)) for t in tranche.grant.tranches
                          if t.status != 'cancelled' and t.id != tranche.id), Decimal('0'))
            if others + amount > Decimal(str(tranche.grant.amount)):
                raise BadRequest('Tranches would exceed the grant amount')
            tranche.amount = amount
        if 'expected_date' in data:
            tranche.expected_date = _date(data['expected_date'], 'expected_date')
        for field in ('description', 'conditions'):
            if field in data:
                setattr(tranche, field, data[field] or None)
    except (BadRequest, PostingError) as error:
        return _error(error)
    db.session.commit()
    return jsonify(grant_service.serialize_tranche(tranche))


@grant_management_bp.route('/tranches/<int:tranche_id>/receive', methods=['POST'])
@check_permission('grant_receive')
def receive_tranche(tranche_id):
    tranche = db.session.get(GrantTranche, tranche_id)
    if tranche is None or _grant(tranche.grant_id) is None:
        return _not_found('Tranche')
    data = request.get_json(silent=True) or {}
    try:
        bank = db.session.get(BankAccount, int(data['bank_account_id'])) if data.get('bank_account_id') else None
        on_date = _date(data.get('received_date') or date.today().isoformat(), 'received_date')
        entry = grant_service.receive_tranche(tranche, bank, data.get('amount'), on_date, g.current_user,
                                              exchange_rate=data.get('exchange_rate'))
    except (BadRequest, PostingError, ValueError) as error:
        db.session.rollback()
        return _error(error)
    db.session.commit()
    return jsonify({**grant_service.serialize_tranche(tranche), 'message': 'Tranche received and posted',
                    'entry': _entry(entry)})


@grant_management_bp.route('/tranches/<int:tranche_id>/cancel', methods=['POST'])
@check_permission('grant_update')
def cancel_tranche(tranche_id):
    tranche = db.session.get(GrantTranche, tranche_id)
    if tranche is None or _grant(tranche.grant_id) is None:
        return _not_found('Tranche')
    if tranche.status != 'planned':
        return jsonify({'message': f'Only planned tranches can be cancelled; this one is {tranche.status}'}), 409
    tranche.status = 'cancelled'
    log_audit_trail('grant_tranches', tranche.id, 'CANCEL', new_values={'status': 'cancelled'}, commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_tranche(tranche))


@grant_management_bp.route('/<int:grant_id>/recognize', methods=['POST'])
@check_permission('grant_receive')
def recognize_grant(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        on_date = _date(data.get('date') or grant.start_date.isoformat(), 'date')
        entry = grant_service.recognize(grant, g.current_user, on_date, data.get('exchange_rate'))
    except (BadRequest, PostingError) as error:
        db.session.rollback()
        return _error(error)
    db.session.commit()
    return jsonify({'message': 'Grant recognized', 'entry': _entry(entry), 'terms': _terms(grant)})


# --------------------------------------------------------------------------- categories
def _category_accounts(raw):
    if not isinstance(raw, list):
        raise BadRequest('account_ids must be a list')
    accounts = []
    for account_id in raw:
        account = db.session.get(Account, int(account_id))
        if account is None or account.account_type != AccountType.EXPENSE:
            raise BadRequest(f'account {account_id} is not an expense account')
        accounts.append(account)
    return accounts


def _check_category_overlap(grant, category, accounts):
    """An account may count against only one category of a grant."""
    ids = set()
    for account in accounts:
        ids |= grant_service.account_subtree_ids(account.id)
    for other in grant.budget_categories:
        if other is category:
            continue
        overlap = ids & grant_service._category_accounts(other)
        if overlap:
            raise BadRequest(f'Some accounts already count against category {other.code}')


@grant_management_bp.route('/<int:grant_id>/categories', methods=['GET'])
@check_permission('grant_read')
def list_categories(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    rows, unmapped = grant_service.category_report(grant)
    return jsonify({'categories': [grant_service.serialize_category(c) for c in grant.budget_categories],
                    'report': rows, 'unbudgeted': unmapped, 'currency': grant.currency.code,
                    'budgeted_total': float(sum((Decimal(str(c.budgeted_amount)) for c in grant.budget_categories),
                                                Decimal('0'))),
                    'grant_amount': float(grant.amount)})


@grant_management_bp.route('/<int:grant_id>/categories', methods=['POST'])
@check_permission('grant_update')
def create_category(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        _open(grant)
        code, name = str(data.get('code') or '').strip(), str(data.get('name') or '').strip()
        if not code or not name:
            raise BadRequest('code and name are required')
        if any(c.code == code for c in grant.budget_categories):
            raise BadRequest(f'Category {code} already exists on this grant')
        amount = _decimal(data.get('budgeted_amount'), 'budgeted_amount', minimum=0)
        total = sum((Decimal(str(c.budgeted_amount)) for c in grant.budget_categories), Decimal('0')) + amount
        if total > Decimal(str(grant.amount)):
            raise BadRequest(f'Categories would exceed the grant amount ({grant.amount})')
        accounts = _category_accounts(data.get('account_ids') or [])
        category = GrantBudgetCategory(grant_id=grant.id, code=code[:20], name=name[:200], budgeted_amount=amount,
                                       flexibility_pct=_decimal(data.get('flexibility_pct'), 'flexibility_pct',
                                                                required=False, minimum=0),
                                       sort_order=int(data.get('sort_order') or len(grant.budget_categories)))
        _check_category_overlap(grant, category, accounts)
    except (BadRequest, PostingError, ValueError) as error:
        return _error(error)
    category.accounts = accounts
    db.session.add(category)
    db.session.flush()
    log_audit_trail('grant_budget_categories', category.id, 'INSERT',
                    new_values=grant_service.serialize_category(category), commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_category(category)), 201


@grant_management_bp.route('/categories/<int:category_id>', methods=['PUT'])
@check_permission('grant_update')
def update_category(category_id):
    category = db.session.get(GrantBudgetCategory, category_id)
    if category is None or _grant(category.grant_id) is None:
        return _not_found('Category')
    grant = category.grant
    data = request.get_json(silent=True) or {}
    old = grant_service.serialize_category(category)
    try:
        _open(grant)
        if 'name' in data and str(data['name']).strip():
            category.name = str(data['name']).strip()[:200]
        if 'budgeted_amount' in data:
            amount = _decimal(data['budgeted_amount'], 'budgeted_amount', minimum=0)
            others = sum((Decimal(str(c.budgeted_amount)) for c in grant.budget_categories if c is not category),
                         Decimal('0'))
            if others + amount > Decimal(str(grant.amount)):
                raise BadRequest('Categories would exceed the grant amount')
            category.budgeted_amount = amount
        if 'flexibility_pct' in data:
            category.flexibility_pct = _decimal(data['flexibility_pct'], 'flexibility_pct', required=False, minimum=0)
        if 'sort_order' in data:
            category.sort_order = int(data['sort_order'] or 0)
        if 'account_ids' in data:
            accounts = _category_accounts(data['account_ids'] or [])
            _check_category_overlap(grant, category, accounts)
            category.accounts = accounts
    except (BadRequest, PostingError, ValueError) as error:
        db.session.rollback()
        return _error(error)
    log_audit_trail('grant_budget_categories', category.id, 'UPDATE', old_values=old,
                    new_values=grant_service.serialize_category(category), commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_category(category))


@grant_management_bp.route('/categories/<int:category_id>', methods=['DELETE'])
@check_permission('grant_update')
def delete_category(category_id):
    category = db.session.get(GrantBudgetCategory, category_id)
    if category is None or _grant(category.grant_id) is None:
        return _not_found('Category')
    rows, _ = grant_service.category_report(category.grant)
    if any(r['id'] == category.id and r['actual_base'] for r in rows):
        return jsonify({'message': 'Spending is already recorded against this category; '
                                   'set its budget to zero instead'}), 409
    log_audit_trail('grant_budget_categories', category.id, 'DELETE',
                    old_values=grant_service.serialize_category(category), commit=False)
    db.session.delete(category)
    db.session.commit()
    return jsonify({'message': 'Category deleted'})


# --------------------------------------------------------------------------- eligibility rules
def _rule_from(data, rule=None):
    rule = rule or CostEligibilityRule()
    if 'account_id' in data or rule.account_id is None:
        account = db.session.get(Account, int(data.get('account_id') or 0)) if data.get('account_id') else None
        if account is None:
            raise BadRequest('account_id is required')
        rule.account_id = account.id
    if 'rule_type' in data or rule.rule_type is None:
        if data.get('rule_type') not in grant_service.RULE_TYPES:
            raise BadRequest(f'rule_type must be one of {", ".join(grant_service.RULE_TYPES)}')
        rule.rule_type = data['rule_type']
    if 'value' in data:
        rule.value = _decimal(data['value'], 'value', required=False, minimum=0)
    if rule.rule_type in ('max_amount', 'max_percent') and rule.value is None:
        raise BadRequest(f'{rule.rule_type} needs a value')
    if rule.rule_type == 'max_percent' and rule.value > 100:
        raise BadRequest('max_percent cannot exceed 100')
    if 'description' in data:
        rule.description = (data['description'] or '')[:300] or None
    if 'is_active' in data:
        rule.is_active = parse_bool(data['is_active'])
    return rule


@grant_management_bp.route('/<int:grant_id>/rules', methods=['GET'])
@check_permission('grant_read')
def list_grant_rules(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    return jsonify({'rules': [grant_service.serialize_rule(r) for r in grant_service.rules_for(grant)]})


@grant_management_bp.route('/<int:grant_id>/rules', methods=['POST'])
@check_permission('grant_update')
def create_grant_rule(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    return _save_new_rule(request.get_json(silent=True) or {}, grant_id=grant.id)


@grant_management_bp.route('/donor-rules', methods=['GET'])
@check_permission('grant_read')
def list_donor_rules():
    query = CostEligibilityRule.query.filter(CostEligibilityRule.donor_id.isnot(None))
    if request.args.get('donor_id', type=int):
        query = query.filter_by(donor_id=request.args.get('donor_id', type=int))
    return jsonify({'rules': [grant_service.serialize_rule(r) for r in query.order_by(CostEligibilityRule.id)]})


@grant_management_bp.route('/donor-rules', methods=['POST'])
@check_permission('grant_update')
def create_donor_rule():
    data = request.get_json(silent=True) or {}
    try:
        donor = db.session.get(Donor, int(data.get('donor_id') or 0)) if data.get('donor_id') else None
    except (TypeError, ValueError):
        donor = None
    if donor is None:
        return jsonify({'message': 'donor_id is required'}), 400
    return _save_new_rule(data, donor_id=donor.id)


def _save_new_rule(data, grant_id=None, donor_id=None):
    try:
        rule = _rule_from(data)
    except (BadRequest, ValueError) as error:
        return _error(error)
    rule.grant_id, rule.donor_id, rule.created_by = grant_id, donor_id, g.current_user.id
    db.session.add(rule)
    db.session.flush()
    log_audit_trail('cost_eligibility_rules', rule.id, 'INSERT', new_values=grant_service.serialize_rule(rule),
                    commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_rule(rule)), 201


@grant_management_bp.route('/rules/<int:rule_id>', methods=['PUT'])
@check_permission('grant_update')
def update_rule(rule_id):
    rule = db.session.get(CostEligibilityRule, rule_id)
    if rule is None:
        return _not_found('Rule')
    old = grant_service.serialize_rule(rule)
    try:
        _rule_from(request.get_json(silent=True) or {}, rule)
    except (BadRequest, ValueError) as error:
        db.session.rollback()
        return _error(error)
    log_audit_trail('cost_eligibility_rules', rule.id, 'UPDATE', old_values=old,
                    new_values=grant_service.serialize_rule(rule), commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_rule(rule))


@grant_management_bp.route('/rules/<int:rule_id>', methods=['DELETE'])
@check_permission('grant_update')
def deactivate_rule(rule_id):
    """Rules are deactivated, not deleted, so past checks stay explainable."""
    rule = db.session.get(CostEligibilityRule, rule_id)
    if rule is None:
        return _not_found('Rule')
    rule.is_active = False
    log_audit_trail('cost_eligibility_rules', rule.id, 'DEACTIVATE', new_values={'is_active': False}, commit=False)
    db.session.commit()
    return jsonify(grant_service.serialize_rule(rule))


# --------------------------------------------------------------------------- release
@grant_management_bp.route('/<int:grant_id>/release', methods=['POST'])
@check_permission('grant_receive')
def release_grant(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        _open(grant)
        as_of = _date(data.get('as_of') or date.today().isoformat(), 'as_of')
        entry = grant_service.release(grant, as_of, g.current_user)
    except (BadRequest, PostingError) as error:
        db.session.rollback()
        return _error(error)
    db.session.commit()
    return jsonify({'message': 'Released from restriction' if entry else 'Nothing to release',
                    'entry': _entry(entry), 'amount': float(entry.total_debit) if entry else 0.0})


@grant_management_bp.route('/release', methods=['POST'])
@check_permission('grant_receive')
def release_all():
    data = request.get_json(silent=True) or {}
    try:
        as_of = _date(data.get('as_of') or date.today().isoformat(), 'as_of')
    except BadRequest as error:
        return _error(error)
    results, errors = [], []
    for grant in Grant.query.filter(Grant.closed_at.is_(None)).order_by(Grant.grant_number).all():
        try:
            entry = grant_service.release(grant, as_of, g.current_user)
        except PostingError as error:
            errors.append({'grant_number': grant.grant_number, 'message': error.message})
            continue
        if entry:
            results.append({'grant_number': grant.grant_number, 'amount': float(entry.total_debit),
                            'entry': _entry(entry)})
    db.session.commit()
    return jsonify({'as_of': as_of.isoformat(), 'released': results, 'errors': errors})


# --------------------------------------------------------------------------- report
@grant_management_bp.route('/<int:grant_id>/financial-report', methods=['GET'])
@check_permission('grant_read')
def financial_report(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    try:
        as_of = _date(request.args.get('as_of'), 'as_of', required=False)
    except BadRequest as error:
        return _error(error)
    report = grant_service.financial_report(grant, as_of)
    if request.args.get('format') == 'csv':
        return _report_csv(report)
    return jsonify(report)


def _report_csv(report):
    out = io.StringIO()
    writer = csv.writer(out)
    info = report['grant']
    writer.writerow(['Grant', info['grant_number'], info['title']])
    writer.writerow(['Donor', info['donor']])
    writer.writerow(['Period', info['start_date'], info['end_date']])
    writer.writerow(['As of', report['as_of'], 'Currency', info['currency']])
    writer.writerow([])
    writer.writerow(['Code', 'Category', 'Budget', 'Actual', 'Variance', 'Utilization %'])
    for row in report['categories']:
        writer.writerow([row['code'], row['name'], f"{row['budgeted']:.2f}", f"{row['actual']:.2f}",
                         f"{row['variance']:.2f}", f"{row['utilization_pct']:.1f}"])
    if report['unbudgeted']['actual']:
        writer.writerow(['', 'Not in the donor budget', '', f"{report['unbudgeted']['actual']:.2f}", '', ''])
    writer.writerow([])
    funds = report['funds']
    writer.writerow(['Received', f"{funds['received']:.2f}"])
    writer.writerow(['Spent', f"{funds['spent']:.2f}"])
    writer.writerow(['Balance', f"{funds['balance']:.2f}"])
    check = report['ledger_check']
    writer.writerow(['Ledger check (base)', f"{check['report_total_base']:.2f}", f"{check['ledger_total_base']:.2f}",
                     'matches' if check['matches'] else 'DIFFERENCE'])
    return Response(out.getvalue(), mimetype='text/csv', headers={
        'Content-Disposition': f'attachment; filename=grant-{info["grant_number"]}-{report["as_of"]}.csv'})


# --------------------------------------------------------------------------- closeout
@grant_management_bp.route('/<int:grant_id>/closeout-preview', methods=['GET'])
@check_permission('grant_read')
def closeout_preview(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    try:
        close_date = _date(request.args.get('close_date') or min(date.today(), grant.end_date).isoformat(),
                           'close_date')
        return jsonify(grant_service.closeout_preview(grant, close_date))
    except (BadRequest, PostingError) as error:
        return _error(error)


@grant_management_bp.route('/<int:grant_id>/closeout', methods=['POST'])
@check_permission('grant_closeout')
def closeout_grant(grant_id):
    grant = _grant(grant_id)
    if grant is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        close_date = _date(data.get('close_date') or min(date.today(), grant.end_date).isoformat(), 'close_date')
        result = grant_service.closeout(grant, close_date, data.get('treatment'), g.current_user,
                                        notes=data.get('notes'))
    except (BadRequest, PostingError) as error:
        db.session.rollback()
        return _error(error)
    db.session.commit()
    return jsonify({'message': f'Grant {grant.grant_number} closed out',
                    'release_entry': _entry(result['release_entry']),
                    'closeout_entry': _entry(result['closeout_entry']),
                    'unspent': float(result['unspent']), 'cancelled_tranches': result['cancelled_tranches'],
                    'terms': _terms(grant)})
