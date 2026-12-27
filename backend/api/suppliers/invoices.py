# backend/api/suppliers/invoices.py
"""Supplier invoices in the ledger (G17): create, approve, cancel, AP reconciliation."""
from datetime import date
from decimal import Decimal, InvalidOperation
from flask import g, jsonify, request
from models import (
    Account,
    AccountType,
    CostCenter,
    Currency,
    Project,
    PurchaseOrder,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    db,
)
from services import ap_service, attachment_service, dimensions as dimension_rules, posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission
from utils.query_params import parse_date
from .blueprint import suppliers_bp


@suppliers_bp.route('/<int:supplier_id>/invoices', methods=['GET'])
@check_permission('supplier_read')
def get_supplier_invoices(supplier_id):
    """Get all invoices for a supplier"""
    supplier = db.get_or_404(Supplier, supplier_id)
    
    invoices = SupplierInvoice.query.filter_by(supplier_id=supplier_id).order_by(
        SupplierInvoice.invoice_date.desc()
    ).all()
    
    invoices_data = []
    for invoice in invoices:
        invoices_data.append({
            'id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'invoice_date': invoice.invoice_date.isoformat(),
            'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
            'total_amount': float(invoice.total_amount),
            'paid_amount': float(invoice.paid_amount),
            'outstanding_amount': float(invoice.total_amount - invoice.paid_amount),
            'currency_code': invoice.currency.code,
            'status': invoice.status,
            'days_overdue': (date.today() - invoice.due_date).days if invoice.due_date and date.today() > invoice.due_date and invoice.status == 'pending' else 0,
            'created_at': invoice.created_at.isoformat()
        })
    
    # Calculate summary statistics
    total_invoices = len(invoices_data)
    total_amount = sum(inv['total_amount'] for inv in invoices_data)
    total_paid = sum(inv['paid_amount'] for inv in invoices_data)
    total_outstanding = total_amount - total_paid
    overdue_invoices = len([inv for inv in invoices_data if inv['days_overdue'] > 0])
    
    return jsonify({
        'supplier': {
            'id': supplier.id,
            'supplier_number': supplier.supplier_number,
            'name': supplier.name
        },
        'invoices': invoices_data,
        'summary': {
            'total_invoices': total_invoices,
            'total_amount': total_amount,
            'total_paid': total_paid,
            'total_outstanding': total_outstanding,
            'overdue_invoices': overdue_invoices
        }
    })

def _parse_date(value, field):
    try:
        return parse_date(value)
    except (TypeError, ValueError):
        raise PostingError(f'Invalid {field} format. Use YYYY-MM-DD')


def _optional_id(value, field):
    if value in (None, ''):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise PostingError(f'{field} must be a numeric id')


def _serialize_invoice(invoice):
    return {
        'id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'supplier_id': invoice.supplier_id,
        'supplier_name': invoice.supplier.name,
        'invoice_date': invoice.invoice_date.isoformat(),
        'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
        'total_amount': float(invoice.total_amount),
        'paid_amount': float(invoice.paid_amount or 0),
        'outstanding_amount': float((invoice.total_amount or 0) - (invoice.paid_amount or 0)),
        'currency_id': invoice.currency_id,
        'currency_code': invoice.currency.code,
        'exchange_rate': float(invoice.exchange_rate or 1),
        'status': invoice.status,
        'notes': invoice.notes,
        'purchase_order_id': invoice.purchase_order_id,
        'journal_entry': ({'id': invoice.journal_entry.id, 'entry_number': invoice.journal_entry.entry_number}
                          if invoice.journal_entry else None),
        'created_by': invoice.created_by,
        'approved_by': invoice.approved_by,
        'approved_at': invoice.approved_at.isoformat() if invoice.approved_at else None,
        'attachments': attachment_service.count('supplier_invoice', invoice.id),
        'lines': [{
            'id': l.id, 'line_number': l.line_number, 'account_id': l.account_id,
            'account_code': l.account.code, 'account_name': l.account.name, 'description': l.description,
            'amount': float(l.amount), 'cost_center_id': l.cost_center_id, 'project_id': l.project_id,
            'grant_id': l.grant_id, 'activity_id': l.activity_id, 'budget_line_id': l.budget_line_id,
            'po_line_id': l.po_line_id, 'quantity': float(l.quantity) if l.quantity is not None else None,
        } for l in invoice.lines],
        'created_at': invoice.created_at.isoformat() if invoice.created_at else None,
    }


def _document_lines(raw_lines, on_date, allowed_types=(AccountType.EXPENSE, AccountType.ASSET), with_po=False):
    """Validate document lines (invoice / voucher) -> list of dicts. Raises PostingError.

    with_po: invoice lines may name the purchase order line they bill
    (po_line_id) and the quantity billed, for the three-way match (G24).
    """
    if not isinstance(raw_lines, list) or not raw_lines:
        raise PostingError('At least one line is required')
    result = []
    for number, raw in enumerate(raw_lines, start=1):
        if not isinstance(raw, dict):
            raise PostingError(f'Line {number}: invalid line format')
        account_id = _optional_id(raw.get('account_id'), f'Line {number}: account_id')
        account = db.session.get(Account, account_id) if account_id else None
        if account is None or not account.is_active or not account.is_postable:
            raise PostingError(f'Line {number}: account not found, inactive or a header account')
        if account.account_type not in allowed_types:
            raise PostingError(f"Line {number}: account {account.code} must be "
                               f"{' or '.join(t.value for t in allowed_types)}")
        try:
            amount = posting.money(Decimal(str(raw.get('amount'))))
        except (InvalidOperation, ValueError, TypeError):
            raise PostingError(f'Line {number}: invalid amount')
        if amount <= 0:
            raise PostingError(f'Line {number}: amount must be positive')
        cost_center_id = _optional_id(raw.get('cost_center_id'), f'Line {number}: cost_center_id')
        if cost_center_id is not None and not db.session.get(CostCenter, cost_center_id):
            raise PostingError(f'Line {number}: cost center {cost_center_id} not found')
        project_id = _optional_id(raw.get('project_id'), f'Line {number}: project_id')
        if project_id is not None and not db.session.get(Project, project_id):
            raise PostingError(f'Line {number}: project {project_id} not found')
        try:
            dims = dimension_rules.resolve(
                account, on_date, project_id=project_id,
                **{name: _optional_id(raw.get(name), f'Line {number}: {name}') for name in dimension_rules.DIMENSIONS})
        except dimension_rules.DimensionError as error:
            raise PostingError(f'Line {number}: {error}')
        row = {'line_number': number, 'account_id': account.id, 'amount': amount,
               'description': (raw.get('description') or None), 'cost_center_id': cost_center_id, **dims}
        if with_po:
            row['po_line_id'] = _optional_id(raw.get('po_line_id'), f'Line {number}: po_line_id')
            if raw.get('quantity') not in (None, ''):
                try:
                    row['quantity'] = Decimal(str(raw['quantity']))
                except (InvalidOperation, ValueError):
                    raise PostingError(f'Line {number}: invalid quantity')
                if row['quantity'] <= 0:
                    raise PostingError(f'Line {number}: quantity must be positive')
        result.append(row)
    return result


def _currency_and_rate(data, on_date):
    currency_id = _optional_id(data.get('currency_id'), 'currency_id')
    currency = db.session.get(Currency, currency_id) if currency_id else posting.base_currency()
    if currency is None or not currency.is_active:
        raise PostingError('Invalid currency')
    if posting.is_base(currency):
        return currency, Decimal('1')
    if data.get('exchange_rate') not in (None, ''):
        try:
            rate = Decimal(str(data['exchange_rate']))
        except (InvalidOperation, ValueError):
            raise PostingError('Invalid exchange_rate')
    else:
        rate = posting.rate_for(currency, on_date)
    if rate is None or rate <= 0:
        raise PostingError(f'No exchange rate for {currency.code} on {on_date.isoformat()}')
    return currency, rate


@suppliers_bp.route('/invoices', methods=['POST'])
@check_permission('supplier_invoice_create')
def create_supplier_invoice():
    """Record a supplier invoice as a draft (G17).

    Body: supplier_id, invoice_number, invoice_date, due_date?, total_amount,
    currency_id?, exchange_rate?, purchase_order_id?, notes?, and either
    lines [{account_id, amount, description?, cost_center_id?, project_id?,
    grant_id?, activity_id?, budget_line_id?}] or expense_account_id (one line
    for the total). Approval posts it to the ledger.
    """
    data = request.get_json(silent=True) or {}
    try:
        missing = [f for f in ('supplier_id', 'invoice_number', 'invoice_date', 'total_amount') if not data.get(f)]
        if missing:
            raise PostingError(f"Missing required fields: {', '.join(missing)}")
        supplier = db.session.get(Supplier, _optional_id(data['supplier_id'], 'supplier_id'))
        if not supplier or not supplier.is_active:
            raise PostingError('Invalid or inactive supplier')
        if SupplierInvoice.query.filter_by(supplier_id=supplier.id, invoice_number=data['invoice_number']).first():
            raise PostingError('Invoice number already exists for this supplier')
        invoice_date = _parse_date(data['invoice_date'], 'invoice date')
        due_date = _parse_date(data['due_date'], 'due date') if data.get('due_date') else None
        if due_date and due_date < invoice_date:
            raise PostingError('Due date cannot be before the invoice date')
        try:
            total_amount = posting.money(Decimal(str(data['total_amount'])))
        except (InvalidOperation, ValueError, TypeError):
            raise PostingError('Invalid total amount')
        if total_amount <= 0:
            raise PostingError('Invalid total amount')
        currency, rate = _currency_and_rate(data, invoice_date)

        raw_lines = data.get('lines')
        if not raw_lines and data.get('expense_account_id'):
            raw_lines = [{'account_id': data['expense_account_id'], 'amount': str(total_amount),
                          'description': data.get('notes'), 'project_id': data.get('project_id'),
                          'cost_center_id': data.get('cost_center_id'), 'grant_id': data.get('grant_id')}]
        if not raw_lines:
            raise PostingError('Give the invoice lines (or expense_account_id) so it can be posted')
        lines = _document_lines(raw_lines, invoice_date, with_po=True)
        if sum((l['amount'] for l in lines), Decimal('0')) != total_amount:
            raise PostingError('Invoice lines must add up to the total amount')

        po_id = _optional_id(data.get('purchase_order_id'), 'purchase_order_id')
        if po_id is not None:
            po = db.session.get(PurchaseOrder, po_id)
            if po is None or po.supplier_id != supplier.id:
                raise PostingError('Purchase order not found for this supplier')
            if po.status not in ('approved', 'ordered', 'partially_received', 'received'):
                raise PostingError('The purchase order is not approved')
            po_line_ids = {l.id for l in po.lines}
            if any(l.get('po_line_id') and l['po_line_id'] not in po_line_ids for l in lines):
                raise PostingError('Invoice lines name lines of another purchase order')
        elif any(l.get('po_line_id') for l in lines):
            raise PostingError('Give purchase_order_id for lines that bill purchase order lines')
    except PostingError as error:
        return jsonify({'message': error.message}), error.status

    invoice = SupplierInvoice(
        supplier_id=supplier.id, invoice_number=data['invoice_number'], invoice_date=invoice_date,
        due_date=due_date, total_amount=total_amount, paid_amount=Decimal('0'), currency_id=currency.id,
        exchange_rate=rate, status='draft', notes=data.get('notes'), purchase_order_id=po_id,
        created_by=g.current_user.id)
    for line in lines:
        invoice.lines.append(SupplierInvoiceLine(**line))
    db.session.add(invoice)
    db.session.flush()
    log_audit_trail('supplier_invoices', invoice.id, 'INSERT', new_values={
        'supplier_id': invoice.supplier_id, 'invoice_number': invoice.invoice_number,
        'total_amount': str(invoice.total_amount), 'status': 'draft'}, commit=False)
    db.session.commit()
    body = _serialize_invoice(invoice)
    body['message'] = 'Supplier invoice recorded as draft; approve it to post it'
    return jsonify(body), 201


@suppliers_bp.route('/invoices/<int:invoice_id>', methods=['GET'])
@check_permission('supplier_read')
def get_supplier_invoice(invoice_id):
    return jsonify(_serialize_invoice(db.get_or_404(SupplierInvoice, invoice_id)))


@suppliers_bp.route('/invoices/<int:invoice_id>/approve', methods=['POST'])
@check_permission('supplier_invoice_approve')
def approve_supplier_invoice(invoice_id):
    """Approve a draft invoice: Dr expense/asset lines, Cr accounts payable."""
    invoice = db.get_or_404(SupplierInvoice, invoice_id)
    try:
        warnings = ap_service.approve_invoice(invoice, g.current_user)
    except PostingError as error:
        db.session.rollback()
        return jsonify({'message': error.message}), error.status
    log_audit_trail('supplier_invoices', invoice.id, 'APPROVE', old_values={'status': 'draft'},
                    new_values={'status': invoice.status, 'journal_entry_id': invoice.journal_entry_id},
                    commit=False)
    db.session.commit()
    body = _serialize_invoice(invoice)
    body['budget_warnings'] = warnings
    body['message'] = 'Invoice approved and posted'
    return jsonify(body)


@suppliers_bp.route('/invoices/<int:invoice_id>/cancel', methods=['POST'])
@check_permission('supplier_invoice_create')
def cancel_supplier_invoice(invoice_id):
    invoice = db.get_or_404(SupplierInvoice, invoice_id)
    if invoice.status != 'draft':
        return jsonify({'message': 'Only draft invoices can be cancelled; reverse a posted invoice with a credit note'}), 409
    invoice.status = 'cancelled'
    log_audit_trail('supplier_invoices', invoice.id, 'CANCEL', old_values={'status': 'draft'},
                    new_values={'status': 'cancelled'}, commit=False)
    db.session.commit()
    return jsonify(_serialize_invoice(invoice))


@suppliers_bp.route('/reconciliation/ap', methods=['GET'])
@check_permission('reports_read')
def ap_reconciliation():
    """Accounts payable in the ledger vs open supplier balances."""
    try:
        as_of = (_parse_date(request.args['as_of_date'], 'as_of_date')
                 if request.args.get('as_of_date') else date.today())
        return jsonify(ap_service.ap_reconciliation(as_of))
    except PostingError as error:
        return jsonify({'message': error.message}), error.status
