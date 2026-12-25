# backend/api/procurement.py
"""Procurement endpoints (G24), under /api/v1/procurement.

Thresholds    GET/POST /thresholds, PUT /thresholds/<id>
Requisitions  GET/POST /requisitions, GET/PUT/DELETE /requisitions/<id>,
              POST /requisitions/<id>/submit|approve|reject|cancel,
              GET  /requisitions/<id>/threshold,
              POST /requisitions/<id>/rfq, POST /requisitions/<id>/purchase-order (direct)
RFQs          GET /rfqs, GET /rfqs/<id>, POST /rfqs/<id>/quotations,
              GET /rfqs/<id>/comparison, POST /rfqs/<id>/award, POST /rfqs/<id>/cancel
Receipts      GET/POST /purchase-orders/<id>/receipts, GET /purchase-orders/<id>/matching
Orders        GET /purchase-orders (all suppliers)
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from models import (db, Account, BudgetLine, Currency, Donor, Grant, OrgUnit, ProcurementThreshold, Project,
                    PurchaseOrder, PurchaseRequisition, PurchaseRequisitionLine, Quotation, RequestForQuotation,
                    Supplier)
from services import procurement_service as procurement
from services import posting_service as posting
from services import scope_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission
from utils.numbering import next_number
from utils.query_params import parse_bool

procurement_bp = Blueprint('procurement', __name__)

METHODS = ('direct', 'rfq', 'tender')


def _error(error):
    db.session.rollback()
    return jsonify({'message': error.message}), error.status


def _date(value, field, required=False):
    if value in (None, ''):
        if required:
            raise PostingError(f'{field} is required (YYYY-MM-DD)')
        return None
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').date()
    except ValueError:
        raise PostingError(f'{field} must use YYYY-MM-DD')


def _decimal(value, field, required=True, minimum=None):
    if value in (None, ''):
        if required:
            raise PostingError(f'{field} is required')
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise PostingError(f'{field} must be a number')
    if minimum is not None and number < minimum:
        raise PostingError(f'{field} must be at least {minimum}')
    return number


def _id(value, field):
    if value in (None, ''):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise PostingError(f'{field} must be an id')


def _requisition(pr_id):
    pr = db.session.get(PurchaseRequisition, pr_id)
    if pr is not None:
        scope_service.require_unit_visible(pr.org_unit_id, pr.project_id)
    return pr


def _not_found(what):
    return jsonify({'message': f'{what} not found'}), 404


# --------------------------------------------------------------------------- thresholds
def _apply_threshold(rule, data):
    if 'donor_id' in data:
        donor_id = _id(data['donor_id'], 'donor_id')
        if donor_id is not None and db.session.get(Donor, donor_id) is None:
            raise PostingError('donor not found')
        rule.donor_id = donor_id
    if 'min_amount' in data or rule.min_amount is None:
        rule.min_amount = _decimal(data.get('min_amount', 0), 'min_amount', minimum=0)
    if 'max_amount' in data:
        rule.max_amount = _decimal(data['max_amount'], 'max_amount', required=False, minimum=0)
    if rule.max_amount is not None and rule.max_amount <= rule.min_amount:
        raise PostingError('max_amount must be above min_amount')
    if 'method' in data or rule.method is None:
        if data.get('method') not in METHODS:
            raise PostingError(f'method must be one of {", ".join(METHODS)}')
        rule.method = data['method']
    if 'min_quotations' in data or rule.min_quotations is None:
        count = int(data.get('min_quotations') or 1)
        if count < 1:
            raise PostingError('min_quotations must be at least 1')
        rule.min_quotations = count
    if 'description' in data:
        rule.description = (data['description'] or '')[:200] or None
    if 'is_active' in data:
        rule.is_active = parse_bool(data['is_active'])


@procurement_bp.route('/thresholds', methods=['GET'])
@check_permission('requisition_read')
def list_thresholds():
    rules = ProcurementThreshold.query.order_by(ProcurementThreshold.donor_id, ProcurementThreshold.min_amount).all()
    return jsonify({'thresholds': [procurement.serialize_threshold(r) for r in rules]})


@procurement_bp.route('/thresholds', methods=['POST'])
@check_permission('procurement_policy_manage')
def create_threshold():
    rule = ProcurementThreshold()
    try:
        _apply_threshold(rule, request.get_json(silent=True) or {})
    except (PostingError, ValueError) as error:
        return _error(error if isinstance(error, PostingError) else PostingError(str(error)))
    db.session.add(rule)
    db.session.flush()
    log_audit_trail('procurement_thresholds', rule.id, 'INSERT', new_values=procurement.serialize_threshold(rule),
                    commit=False)
    db.session.commit()
    return jsonify(procurement.serialize_threshold(rule)), 201


@procurement_bp.route('/thresholds/<int:rule_id>', methods=['PUT'])
@check_permission('procurement_policy_manage')
def update_threshold(rule_id):
    rule = db.session.get(ProcurementThreshold, rule_id)
    if rule is None:
        return _not_found('Threshold')
    old = procurement.serialize_threshold(rule)
    try:
        _apply_threshold(rule, request.get_json(silent=True) or {})
    except (PostingError, ValueError) as error:
        return _error(error if isinstance(error, PostingError) else PostingError(str(error)))
    log_audit_trail('procurement_thresholds', rule.id, 'UPDATE', old_values=old,
                    new_values=procurement.serialize_threshold(rule), commit=False)
    db.session.commit()
    return jsonify(procurement.serialize_threshold(rule))


# --------------------------------------------------------------------------- requisitions
def _pr_lines(raw_lines, on_date, project_id):
    from services import dimensions
    if not isinstance(raw_lines, list) or not raw_lines:
        raise PostingError('At least one line is required')
    lines = []
    for number, raw in enumerate(raw_lines, start=1):
        description = str(raw.get('description') or '').strip()
        if not description:
            raise PostingError(f'Line {number}: description is required')
        quantity = _decimal(raw.get('quantity'), f'Line {number}: quantity', minimum=Decimal('0.01'))
        price = _decimal(raw.get('estimated_unit_price'), f'Line {number}: estimated_unit_price', minimum=0)
        account_id = _id(raw.get('account_id'), f'Line {number}: account_id')
        budget_line_id = _id(raw.get('budget_line_id'), f'Line {number}: budget_line_id')
        if budget_line_id is not None:
            budget_line = db.session.get(BudgetLine, budget_line_id)
            if budget_line is None:
                raise PostingError(f'Line {number}: budget line not found')
            account_id = account_id or budget_line.account_id
        account = db.session.get(Account, account_id) if account_id else None
        if account_id and account is None:
            raise PostingError(f'Line {number}: account not found')
        grant_id = _id(raw.get('grant_id'), f'Line {number}: grant_id')
        try:
            dims = dimensions.resolve(account, on_date, project_id=project_id, grant_id=grant_id,
                                      budget_line_id=budget_line_id)
        except dimensions.DimensionError as error:
            raise PostingError(f'Line {number}: {error}')
        if project_id is not None and dims['project_id'] not in (None, project_id):
            raise PostingError(f'Line {number}: belongs to another project')
        lines.append(PurchaseRequisitionLine(
            line_number=number, description=description[:200], quantity=quantity, estimated_unit_price=price,
            account_id=account_id, budget_line_id=budget_line_id, grant_id=grant_id))
    return lines


def _apply_pr(pr, data, user):
    if 'request_date' in data or pr.request_date is None:
        pr.request_date = _date(data.get('request_date'), 'request_date') or date.today()
    if 'needed_by' in data:
        pr.needed_by = _date(data['needed_by'], 'needed_by')
    if 'project_id' in data:
        project_id = _id(data['project_id'], 'project_id')
        project = db.session.get(Project, project_id) if project_id else None
        if project_id and project is None:
            raise PostingError('project not found')
        if project is not None:
            if project.status == 'closed':
                raise PostingError(f'Project {project.code} is closed', 409)
            scope_service.require_project_visible(project)
        pr.project_id = project_id
    if 'org_unit_id' in data:
        unit_id = _id(data['org_unit_id'], 'org_unit_id')
        if unit_id is not None and db.session.get(OrgUnit, unit_id) is None:
            raise PostingError('org unit not found')
        pr.org_unit_id = unit_id
    if pr.org_unit_id is None:
        project = db.session.get(Project, pr.project_id) if pr.project_id else None
        pr.org_unit_id = (project.org_unit_id if project else None) or user.org_unit_id
    if 'currency_id' in data or pr.currency_id is None:
        currency_id = _id(data.get('currency_id'), 'currency_id')
        currency = db.session.get(Currency, currency_id) if currency_id else posting.base_currency()
        if currency is None:
            raise PostingError('Invalid currency')
        pr.currency_id = currency.id
    if 'justification' in data:
        pr.justification = data['justification'] or None
    if 'lines' in data or not pr.lines:
        new_lines = _pr_lines(data.get('lines'), pr.request_date, pr.project_id)
        pr.lines = new_lines
    pr.currency = db.session.get(Currency, pr.currency_id)
    pr.estimated_total = procurement.pr_total(pr)


@procurement_bp.route('/requisitions', methods=['GET'])
@check_permission('requisition_read')
def list_requisitions():
    query = PurchaseRequisition.query
    if request.args.get('status'):
        query = query.filter_by(status=request.args['status'])
    if request.args.get('project_id', type=int):
        query = query.filter_by(project_id=request.args.get('project_id', type=int))
    units = scope_service.visible_unit_ids()
    if units is not None:
        projects = scope_service.visible_project_ids() or set()
        query = query.filter(db.or_(PurchaseRequisition.org_unit_id.in_(list(units) or [-1]),
                                    PurchaseRequisition.project_id.in_(list(projects) or [-1])))
    items = query.order_by(PurchaseRequisition.request_date.desc(), PurchaseRequisition.id.desc()).all()
    return jsonify({'requisitions': [procurement.serialize_pr(pr, with_lines=False) for pr in items]})


@procurement_bp.route('/requisitions', methods=['POST'])
@check_permission('requisition_create')
def create_requisition():
    data = request.get_json(silent=True) or {}
    pr = PurchaseRequisition(created_by=g.current_user.id, status='draft')
    try:
        _apply_pr(pr, data, g.current_user)
        pr.pr_number = next_number(PurchaseRequisition.pr_number, f"PR{pr.request_date.strftime('%Y%m')}", 4)
    except PostingError as error:
        return _error(error)
    db.session.add(pr)
    db.session.flush()
    log_audit_trail('purchase_requisitions', pr.id, 'INSERT',
                    new_values={'pr_number': pr.pr_number, 'estimated_total': str(pr.estimated_total)}, commit=False)
    db.session.commit()
    return jsonify(procurement.serialize_pr(pr)), 201


@procurement_bp.route('/requisitions/<int:pr_id>', methods=['GET'])
@check_permission('requisition_read')
def get_requisition(pr_id):
    pr = _requisition(pr_id)
    if pr is None:
        return _not_found('Requisition')
    return jsonify({**procurement.serialize_pr(pr), 'threshold': procurement.pr_threshold(pr)})


@procurement_bp.route('/requisitions/<int:pr_id>', methods=['PUT'])
@check_permission('requisition_create')
def update_requisition(pr_id):
    pr = _requisition(pr_id)
    if pr is None:
        return _not_found('Requisition')
    if pr.status != 'draft':
        return jsonify({'message': 'Only draft requisitions can be changed'}), 409
    try:
        _apply_pr(pr, request.get_json(silent=True) or {}, g.current_user)
    except PostingError as error:
        return _error(error)
    db.session.commit()
    return jsonify(procurement.serialize_pr(pr))


@procurement_bp.route('/requisitions/<int:pr_id>', methods=['DELETE'])
@check_permission('requisition_create')
def delete_requisition(pr_id):
    pr = _requisition(pr_id)
    if pr is None:
        return _not_found('Requisition')
    if pr.status != 'draft':
        return jsonify({'message': 'Only draft requisitions can be deleted; cancel it instead'}), 409
    log_audit_trail('purchase_requisitions', pr.id, 'DELETE', old_values={'pr_number': pr.pr_number}, commit=False)
    db.session.delete(pr)
    db.session.commit()
    return jsonify({'message': 'Requisition deleted'})


@procurement_bp.route('/requisitions/<int:pr_id>/<action>', methods=['POST'])
def requisition_action(pr_id, action):
    handlers = {'submit': ('requisition_create', _submit), 'approve': ('requisition_approve', _approve),
                'reject': ('requisition_approve', _reject), 'cancel': ('requisition_create', _cancel),
                'rfq': ('rfq_manage', _create_rfq), 'purchase-order': ('purchase_order_create', _direct_order)}
    if action not in handlers:
        return _not_found('Action')
    permission, handler = handlers[action]
    return check_permission(permission)(lambda: _run(pr_id, handler))()


def _run(pr_id, handler):
    pr = _requisition(pr_id)
    if pr is None:
        return _not_found('Requisition')
    data = request.get_json(silent=True) or {}
    try:
        result = handler(pr, data)
    except PostingError as error:
        return _error(error)
    db.session.commit()
    return result


def _submit(pr, data):
    procurement.submit(pr, g.current_user)
    return jsonify(procurement.serialize_pr(pr))


def _approve(pr, data):
    warnings = procurement.approve(pr, g.current_user, data.get('notes'))
    return jsonify({**procurement.serialize_pr(pr), 'budget_warnings': warnings,
                    'threshold': procurement.pr_threshold(pr)})


def _reject(pr, data):
    procurement.reject(pr, g.current_user, (data.get('reason') or '').strip())
    return jsonify(procurement.serialize_pr(pr))


def _cancel(pr, data):
    if pr.status in ('ordered', 'cancelled'):
        raise PostingError(f'A {pr.status} requisition cannot be cancelled', 409)
    for rfq in pr.rfqs:
        if rfq.status == 'open':
            rfq.status = 'cancelled'
    pr.status = 'cancelled'
    log_audit_trail('purchase_requisitions', pr.id, 'CANCEL', new_values={'reason': data.get('reason')},
                    commit=False)
    return jsonify(procurement.serialize_pr(pr))


def _create_rfq(pr, data):
    rfq = procurement.create_rfq(pr, g.current_user, _date(data.get('closing_date'), 'closing_date'))
    return jsonify(procurement.serialize_rfq(rfq)), 201


def _direct_order(pr, data):
    supplier = db.session.get(Supplier, _id(data.get('supplier_id'), 'supplier_id') or 0)
    po = procurement.direct_order(pr, supplier, g.current_user, prices=data.get('unit_prices'))
    return jsonify({'id': po.id, 'po_number': po.po_number, 'status': po.status,
                    'total_amount': float(po.total_amount), 'created_by': po.created_by,
                    'procurement_method': po.procurement_method}), 201


@procurement_bp.route('/requisitions/<int:pr_id>/threshold', methods=['GET'])
@check_permission('requisition_read')
def requisition_threshold(pr_id):
    pr = _requisition(pr_id)
    return jsonify(procurement.pr_threshold(pr)) if pr else _not_found('Requisition')


# --------------------------------------------------------------------------- RFQs
def _rfq(rfq_id):
    rfq = db.session.get(RequestForQuotation, rfq_id)
    if rfq is not None:
        _requisition(rfq.requisition_id)
    return rfq


@procurement_bp.route('/rfqs', methods=['GET'])
@check_permission('requisition_read')
def list_rfqs():
    query = RequestForQuotation.query
    if request.args.get('status'):
        query = query.filter_by(status=request.args['status'])
    items = [r for r in query.order_by(RequestForQuotation.id.desc()).all()
             if _visible_pr(r.requisition)]
    return jsonify({'rfqs': [procurement.serialize_rfq(r) for r in items]})


def _visible_pr(pr):
    units = scope_service.visible_unit_ids()
    return units is None or pr.org_unit_id in units or scope_service.project_visible(pr.project_id)


@procurement_bp.route('/rfqs/<int:rfq_id>', methods=['GET'])
@check_permission('requisition_read')
def get_rfq(rfq_id):
    rfq = _rfq(rfq_id)
    if rfq is None:
        return _not_found('RFQ')
    return jsonify({**procurement.serialize_rfq(rfq),
                    'requisition': procurement.serialize_pr(rfq.requisition),
                    'quotations': [procurement.serialize_quotation(q) for q in rfq.quotations]})


@procurement_bp.route('/rfqs/<int:rfq_id>/quotations', methods=['POST'])
@check_permission('rfq_manage')
def add_quotation(rfq_id):
    rfq = _rfq(rfq_id)
    if rfq is None:
        return _not_found('RFQ')
    data = request.get_json(silent=True) or {}
    try:
        supplier = db.session.get(Supplier, _id(data.get('supplier_id'), 'supplier_id') or 0)
        currency_id = _id(data.get('currency_id'), 'currency_id')
        currency = db.session.get(Currency, currency_id) if currency_id else rfq.requisition.currency
        if currency is None:
            raise PostingError('Invalid currency')
        raw = data.get('lines') or []
        prices = {}
        for item in raw:
            prices[int(item['requisition_line_id'])] = _decimal(item.get('unit_price'), 'unit_price', minimum=0)
        quotation = procurement.add_quotation(
            rfq, supplier, currency, _date(data.get('quote_date'), 'quote_date') or date.today(), prices,
            g.current_user, quote_reference=(data.get('quote_reference') or '')[:50] or None,
            valid_until=_date(data.get('valid_until'), 'valid_until'),
            delivery_days=int(data['delivery_days']) if data.get('delivery_days') not in (None, '') else None,
            notes=data.get('notes') or None)
    except (PostingError, KeyError, ValueError) as error:
        return _error(error if isinstance(error, PostingError) else PostingError('Invalid quotation lines'))
    db.session.commit()
    return jsonify(procurement.serialize_quotation(quotation)), 201


@procurement_bp.route('/rfqs/<int:rfq_id>/comparison', methods=['GET'])
@check_permission('requisition_read')
def compare_quotations(rfq_id):
    rfq = _rfq(rfq_id)
    return jsonify(procurement.comparison(rfq)) if rfq else _not_found('RFQ')


@procurement_bp.route('/rfqs/<int:rfq_id>/award', methods=['POST'])
@check_permission('rfq_manage')
def award_rfq(rfq_id):
    rfq = _rfq(rfq_id)
    if rfq is None:
        return _not_found('RFQ')
    data = request.get_json(silent=True) or {}
    try:
        quotation = db.session.get(Quotation, _id(data.get('quotation_id'), 'quotation_id') or 0)
        po = procurement.award(rfq, quotation, g.current_user, data.get('justification'))
    except PostingError as error:
        return _error(error)
    db.session.commit()
    return jsonify({'rfq': procurement.serialize_rfq(rfq),
                    'purchase_order': {'id': po.id, 'po_number': po.po_number, 'status': po.status,
                                       'total_amount': float(po.total_amount), 'created_by': po.created_by}})


@procurement_bp.route('/rfqs/<int:rfq_id>/cancel', methods=['POST'])
@check_permission('rfq_manage')
def cancel_rfq(rfq_id):
    rfq = _rfq(rfq_id)
    if rfq is None:
        return _not_found('RFQ')
    if rfq.status != 'open':
        return jsonify({'message': f'The request is {rfq.status}'}), 409
    rfq.status = 'cancelled'
    log_audit_trail('requests_for_quotation', rfq.id, 'CANCEL', new_values={'status': 'cancelled'}, commit=False)
    db.session.commit()
    return jsonify(procurement.serialize_rfq(rfq))


# --------------------------------------------------------------------------- orders and receipts
def _po(po_id):
    po = db.session.get(PurchaseOrder, po_id)
    if po is not None and po.project_id is not None:
        scope_service.require_project_visible(db.session.get(Project, po.project_id))
    elif po is not None and scope_service.is_limited():
        return None
    return po


@procurement_bp.route('/purchase-orders', methods=['GET'])
@check_permission('purchase_order_read')
def list_purchase_orders():
    query = PurchaseOrder.query
    if request.args.get('status'):
        query = query.filter_by(status=request.args['status'])
    if request.args.get('project_id', type=int):
        query = query.filter_by(project_id=request.args.get('project_id', type=int))
    query = scope_service.filter_by_project_column(query, PurchaseOrder.project_id)
    items = query.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).limit(500).all()
    return jsonify({'purchase_orders': [{
        'id': po.id, 'po_number': po.po_number, 'supplier_id': po.supplier_id, 'supplier_name': po.supplier.name,
        'order_date': po.order_date.isoformat(), 'total_amount': float(po.total_amount or 0),
        'currency_code': po.currency.code, 'status': po.status, 'project_id': po.project_id,
        'created_by': po.created_by, 'purchase_requisition_id': po.purchase_requisition_id,
        'procurement_method': po.procurement_method} for po in items]})


@procurement_bp.route('/purchase-orders/<int:po_id>/receipts', methods=['GET'])
@check_permission('purchase_order_read')
def list_receipts(po_id):
    po = _po(po_id)
    if po is None:
        return _not_found('Purchase order')
    return jsonify({'receipts': [procurement.serialize_receipt(r) for r in po.goods_receipts]})


@procurement_bp.route('/purchase-orders/<int:po_id>/receipts', methods=['POST'])
@check_permission('goods_receipt_create')
def create_receipt(po_id):
    po = _po(po_id)
    if po is None:
        return _not_found('Purchase order')
    data = request.get_json(silent=True) or {}
    try:
        receipt = procurement.receive(po, data.get('lines') or [],
                                      _date(data.get('receipt_date'), 'receipt_date') or date.today(),
                                      g.current_user, notes=data.get('notes'))
    except (PostingError, ValueError, InvalidOperation) as error:
        return _error(error if isinstance(error, PostingError) else PostingError('Invalid receipt lines'))
    db.session.commit()
    return jsonify({**procurement.serialize_receipt(receipt), 'po_status': po.status}), 201


@procurement_bp.route('/purchase-orders/<int:po_id>/matching', methods=['GET'])
@check_permission('purchase_order_read')
def po_matching(po_id):
    po = _po(po_id)
    return jsonify(procurement.matching(po)) if po else _not_found('Purchase order')
