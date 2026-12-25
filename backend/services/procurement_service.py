# backend/services/procurement_service.py
"""Procurement cycle (G24).

    requisition (PR) -> approval -> RFQ with quotations -> comparison ->
    award (creates the PO) -> PO approval -> goods receipt (GRN) ->
    supplier invoice matched to the PO and the GRN (three-way match)

Thresholds decide the method by the PR's estimated value (base currency):
the organization's rules and those of every donor funding the PR (through
the grants on its lines or on its project) apply, and the strictest wins
(most quotations). With no rule, a single quotation (direct purchase) is
enough. A direct purchase order from a PR is allowed only when one
quotation is enough.

Three-way match, when an invoice is approved:
* invoices whose base total reaches invoice_po_required_threshold need a
  purchase order, and every line must name the PO line it bills;
* a line billing a PO line may not take the quantity billed beyond the
  quantity accepted on goods receipts, and its unit price may not exceed the
  PO price by more than match_tolerance_pct.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func

from models import (db, Grant, GoodsReceipt, GoodsReceiptLine, ProcurementThreshold, PurchaseOrder,
                    PurchaseOrderLine, PurchaseRequisition, Quotation, QuotationLine, RequestForQuotation,
                    SupplierInvoice, SupplierInvoiceLine)
from services import approval_service, budget_control
from services import posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.numbering import next_number

METHOD_ORDER = {'direct': 0, 'rfq': 1, 'tender': 2}
RECEIVABLE_PO_STATUSES = ('approved', 'ordered', 'partially_received')
BILLED_INVOICE_STATUSES = ('pending', 'partial', 'paid')


# --------------------------------------------------------------------------- amounts
def _rate(currency, on_date):
    return posting.rate_for(currency, on_date) or Decimal('1')


def pr_total(pr):
    return posting.money(sum((Decimal(str(l.quantity)) * Decimal(str(l.estimated_unit_price)) for l in pr.lines),
                             Decimal('0')))


def pr_base_total(pr):
    return posting.money(pr_total(pr) * _rate(pr.currency, pr.request_date))


def pr_donor_ids(pr):
    grant_ids = {l.grant_id for l in pr.lines if l.grant_id}
    donors = {d for (d,) in db.session.query(Grant.donor_id).filter(Grant.id.in_(grant_ids)).all()} \
        if grant_ids else set()
    if pr.project_id:
        donors |= {d for (d,) in db.session.query(Grant.donor_id).filter(Grant.project_id == pr.project_id).all()}
    return donors


# --------------------------------------------------------------------------- thresholds
def threshold_for(base_amount, donor_ids=()):
    amount = posting.money(base_amount)
    rules = ProcurementThreshold.query.filter_by(is_active=True).all()
    applicable = []
    for rule in rules:
        if rule.donor_id is not None and rule.donor_id not in donor_ids:
            continue
        if amount < posting.money(rule.min_amount):
            continue
        if rule.max_amount is not None and amount >= posting.money(rule.max_amount):
            continue
        applicable.append(rule)
    if not applicable:
        return {'method': 'direct', 'min_quotations': 1, 'rules': [], 'amount': float(amount)}
    strictest = max(applicable, key=lambda r: (r.min_quotations, METHOD_ORDER.get(r.method, 0)))
    method = max((r.method for r in applicable), key=lambda m: METHOD_ORDER.get(m, 0))
    return {'method': method, 'min_quotations': max(r.min_quotations for r in applicable),
            'rules': [serialize_threshold(r) for r in applicable], 'deciding_rule_id': strictest.id,
            'amount': float(amount)}


def pr_threshold(pr):
    return threshold_for(pr_base_total(pr), pr_donor_ids(pr))


# --------------------------------------------------------------------------- requisitions
def submit(pr, user):
    if pr.status != 'draft':
        raise PostingError(f'Only draft requisitions can be submitted; this one is {pr.status}', 409)
    if not pr.lines:
        raise PostingError('A requisition needs at least one line')
    pr.estimated_total = pr_total(pr)
    pr.status = 'submitted'
    pr.submitted_at = datetime.utcnow()
    pr.review_notes = None
    log_audit_trail('purchase_requisitions', pr.id, 'SUBMIT', new_values={'status': 'submitted'},
                    user_id=user.id, commit=False)


def approve(pr, user, notes=None):
    if pr.status != 'submitted':
        raise PostingError(f'Only submitted requisitions can be approved; this one is {pr.status}', 409)
    posting.check_reviewer_id(pr.created_by, user, 'approve', 'requisition')
    base = pr_base_total(pr)
    approval_service.authorize('purchase_requisition', base, user, 'purchase_requisitions', pr.id,
                               org_unit_id=approval_service.document_unit([pr.project_id], pr.org_unit_id),
                               preparer_id=pr.created_by)
    rate = _rate(pr.currency, pr.request_date)
    warnings = budget_control.check_spending(
        [(l.budget_line_id, posting.money(Decimal(str(l.quantity)) * Decimal(str(l.estimated_unit_price)) * rate))
         for l in pr.lines])
    pr.status = 'approved'
    pr.approved_by = user.id
    pr.approved_at = datetime.utcnow()
    pr.review_notes = notes
    log_audit_trail('purchase_requisitions', pr.id, 'APPROVE', new_values={'status': 'approved'},
                    user_id=user.id, commit=False)
    return warnings


def reject(pr, user, reason):
    if pr.status != 'submitted':
        raise PostingError(f'Only submitted requisitions can be rejected; this one is {pr.status}', 409)
    if not reason:
        raise PostingError('A reason is required to reject a requisition')
    posting.check_reviewer_id(pr.created_by, user, 'review', 'requisition')
    pr.status = 'draft'
    pr.review_notes = reason
    log_audit_trail('purchase_requisitions', pr.id, 'REJECT', new_values={'reason': reason},
                    user_id=user.id, commit=False)


# --------------------------------------------------------------------------- RFQ and quotations
def create_rfq(pr, user, closing_date=None):
    if pr.status != 'approved':
        raise PostingError('Only approved requisitions go out for quotation', 409)
    if any(r.status == 'open' for r in pr.rfqs):
        raise PostingError('This requisition already has an open request for quotation', 409)
    rule = pr_threshold(pr)
    today = date.today()
    rfq = RequestForQuotation(
        rfq_number=next_number(RequestForQuotation.rfq_number, f"RFQ{today.strftime('%Y%m')}", 4),
        requisition_id=pr.id, issue_date=today, closing_date=closing_date, method=rule['method'],
        min_quotations=rule['min_quotations'], created_by=user.id)
    db.session.add(rfq)
    db.session.flush()
    log_audit_trail('requests_for_quotation', rfq.id, 'INSERT',
                    new_values={'rfq_number': rfq.rfq_number, 'method': rfq.method,
                                'min_quotations': rfq.min_quotations}, user_id=user.id, commit=False)
    return rfq


def add_quotation(rfq, supplier, currency, quote_date, prices, user, **extra):
    """prices: {requisition_line_id: unit_price} for every requisition line."""
    if rfq.status != 'open':
        raise PostingError(f'The request for quotation is {rfq.status}', 409)
    if supplier is None or not supplier.is_active:
        raise PostingError('supplier_id must be an active supplier')
    if any(q.supplier_id == supplier.id for q in rfq.quotations):
        raise PostingError(f'{supplier.name} has already quoted; change that quotation instead', 409)
    pr_lines = rfq.requisition.lines
    missing = [l.line_number for l in pr_lines if l.id not in prices]
    if missing:
        raise PostingError(f'Quote a price for every requisition line (missing lines {missing})')
    quotation = Quotation(rfq_id=rfq.id, supplier_id=supplier.id, currency_id=currency.id, quote_date=quote_date,
                          total_amount=0, **extra)
    total = Decimal('0')
    for line in pr_lines:
        price = Decimal(str(prices[line.id]))
        if price < 0:
            raise PostingError('Prices cannot be negative')
        quotation.lines.append(QuotationLine(requisition_line_id=line.id, unit_price=price))
        total += price * Decimal(str(line.quantity))
    quotation.total_amount = posting.money(total)
    db.session.add(quotation)
    db.session.flush()
    log_audit_trail('quotations', quotation.id, 'INSERT',
                    new_values={'supplier_id': supplier.id, 'total': str(quotation.total_amount)},
                    user_id=user.id, commit=False)
    return quotation


def quotation_base_total(q):
    return posting.money(Decimal(str(q.total_amount)) * _rate(q.currency, q.quote_date))


def valid_quotations(rfq, on_date=None):
    on_date = on_date or date.today()
    return [q for q in rfq.quotations if q.status != 'rejected' and (q.valid_until is None or q.valid_until >= on_date)]


def comparison(rfq, on_date=None):
    valid = valid_quotations(rfq, on_date)
    ranked = sorted(valid, key=quotation_base_total)
    lowest = ranked[0].id if ranked else None
    rows = []
    for rank, q in enumerate(ranked, start=1):
        rows.append({**serialize_quotation(q), 'rank': rank, 'base_total': float(quotation_base_total(q)),
                     'lowest': q.id == lowest})
    expired = [serialize_quotation(q) for q in rfq.quotations if q not in valid]
    return {'rfq': serialize_rfq(rfq), 'quotations': rows, 'excluded': expired,
            'valid_count': len(valid), 'min_quotations': rfq.min_quotations,
            'enough_quotations': len(valid) >= rfq.min_quotations, 'lowest_quotation_id': lowest}


def _make_po(pr, supplier, currency, prices, user, method, quotation=None):
    order_date = date.today()
    po = PurchaseOrder(
        po_number=next_number(PurchaseOrder.po_number, f"PO{order_date.strftime('%Y%m')}", 4),
        supplier_id=supplier.id, order_date=order_date, currency_id=currency.id, status='pending',
        project_id=pr.project_id, created_by=user.id, purchase_requisition_id=pr.id,
        quotation_id=quotation.id if quotation else None, procurement_method=method,
        notes=f'From requisition {pr.pr_number}')
    db.session.add(po)
    db.session.flush()
    total = Decimal('0')
    for number, line in enumerate(pr.lines, start=1):
        price = Decimal(str(prices[line.id]))
        amount = posting.money(price * Decimal(str(line.quantity)))
        db.session.add(PurchaseOrderLine(
            purchase_order_id=po.id, description=line.description, quantity=line.quantity, unit_price=price,
            total_amount=amount, line_number=number, account_id=line.account_id,
            budget_line_id=line.budget_line_id))
        total += amount
    po.total_amount = total
    pr.status = 'ordered'
    log_audit_trail('purchase_orders', po.id, 'INSERT', new_values={
        'po_number': po.po_number, 'requisition': pr.pr_number, 'method': method,
        'quotation_id': quotation.id if quotation else None, 'total_amount': str(total)},
        user_id=user.id, commit=False)
    return po


def award(rfq, quotation, user, justification=None):
    if rfq.status != 'open':
        raise PostingError(f'The request for quotation is {rfq.status}', 409)
    if quotation is None or quotation.rfq_id != rfq.id:
        raise PostingError('quotation_id must be a quotation of this request')
    posting.check_reviewer_id(rfq.requisition.created_by, user, 'award', 'requisition')
    info = comparison(rfq)
    if not info['enough_quotations']:
        raise PostingError(f"{rfq.method.upper()} needs at least {rfq.min_quotations} valid quotations; "
                           f"{info['valid_count']} received", 409)
    if quotation.id not in [q['id'] for q in info['quotations']]:
        raise PostingError('This quotation has expired or was rejected', 409)
    justification = (justification or '').strip()
    if quotation.id != info['lowest_quotation_id'] and not justification:
        raise PostingError('This is not the lowest quotation; give a justification for the selection')
    prices = {l.requisition_line_id: l.unit_price for l in quotation.lines}
    po = _make_po(rfq.requisition, quotation.supplier, quotation.currency, prices, user, rfq.method, quotation)
    for q in rfq.quotations:
        q.status = 'selected' if q.id == quotation.id else 'rejected'
    rfq.status = 'awarded'
    rfq.selection_justification = justification or 'Lowest valid quotation'
    rfq.awarded_by = user.id
    rfq.awarded_at = datetime.utcnow()
    log_audit_trail('requests_for_quotation', rfq.id, 'AWARD', new_values={
        'quotation_id': quotation.id, 'po_number': po.po_number, 'justification': rfq.selection_justification},
        user_id=user.id, commit=False)
    return po


def direct_order(pr, supplier, user, prices=None, currency=None):
    if pr.status != 'approved':
        raise PostingError('Only approved requisitions can be ordered', 409)
    rule = pr_threshold(pr)
    if rule['min_quotations'] > 1:
        raise PostingError(f"This purchase needs a {rule['method']} with at least {rule['min_quotations']} "
                           'quotations; create a request for quotation', 409)
    if supplier is None or not supplier.is_active:
        raise PostingError('supplier_id must be an active supplier')
    prices = {int(k): v for k, v in (prices or {}).items()}
    full = {l.id: prices.get(l.id, l.estimated_unit_price) for l in pr.lines}
    return _make_po(pr, supplier, currency or pr.currency, full, user, 'direct')


# --------------------------------------------------------------------------- goods receipts
def received_quantities(po_line_id):
    received, accepted = db.session.query(
        func.coalesce(func.sum(GoodsReceiptLine.quantity_received), 0),
        func.coalesce(func.sum(GoodsReceiptLine.quantity_accepted), 0),
    ).filter(GoodsReceiptLine.po_line_id == po_line_id).one()
    return Decimal(str(received)), Decimal(str(accepted))


def billed_quantity(po_line_id, exclude_invoice_id=None):
    query = db.session.query(func.coalesce(func.sum(SupplierInvoiceLine.quantity), 0)).join(
        SupplierInvoice, SupplierInvoiceLine.invoice_id == SupplierInvoice.id
    ).filter(SupplierInvoiceLine.po_line_id == po_line_id, SupplierInvoice.status.in_(BILLED_INVOICE_STATUSES))
    if exclude_invoice_id is not None:
        query = query.filter(SupplierInvoice.id != exclude_invoice_id)
    return Decimal(str(query.scalar()))


def receive(po, lines, receipt_date, user, notes=None):
    if po.status not in RECEIVABLE_PO_STATUSES:
        raise PostingError(f'Goods can be received only on approved purchase orders; this one is {po.status}', 409)
    if not lines:
        raise PostingError('A goods receipt needs at least one line')
    po_lines = {l.id: l for l in po.lines}
    receipt = GoodsReceipt(
        grn_number=next_number(GoodsReceipt.grn_number, f"GRN{receipt_date.strftime('%Y%m')}", 4),
        purchase_order_id=po.id, receipt_date=receipt_date, received_by=user.id, notes=notes)
    for raw in lines:
        po_line = po_lines.get(int(raw.get('po_line_id') or 0))
        if po_line is None:
            raise PostingError('Each line must name a line of this purchase order (po_line_id)')
        quantity = Decimal(str(raw.get('quantity_received') or 0))
        accepted = Decimal(str(raw.get('quantity_accepted', quantity) or 0))
        if quantity <= 0 or accepted < 0 or accepted > quantity:
            raise PostingError(f'Line {po_line.line_number}: quantities must be positive and accepted <= received')
        _, already = received_quantities(po_line.id)
        if already + accepted > Decimal(str(po_line.quantity)):
            raise PostingError(f'Line {po_line.line_number}: accepting {accepted} would exceed the ordered '
                               f'{po_line.quantity} ({already} already accepted)', 409)
        receipt.lines.append(GoodsReceiptLine(po_line_id=po_line.id, quantity_received=quantity,
                                              quantity_accepted=accepted, notes=(raw.get('notes') or '')[:200] or None))
    db.session.add(receipt)
    db.session.flush()
    complete = all(received_quantities(l.id)[1] >= Decimal(str(l.quantity)) for l in po.lines)
    old = po.status
    po.status = 'received' if complete else 'partially_received'
    log_audit_trail('goods_receipts', receipt.id, 'INSERT', new_values={
        'grn_number': receipt.grn_number, 'po_number': po.po_number, 'po_status': po.status},
        old_values={'po_status': old}, user_id=user.id, commit=False)
    return receipt


def matching(po):
    rows = []
    for line in po.lines:
        received, accepted = received_quantities(line.id)
        billed = billed_quantity(line.id)
        rows.append({'po_line_id': line.id, 'line_number': line.line_number, 'description': line.description,
                     'ordered': float(line.quantity), 'unit_price': float(line.unit_price),
                     'received': float(received), 'accepted': float(accepted), 'billed': float(billed),
                     'billable': float(accepted - billed)})
    return {'purchase_order_id': po.id, 'po_number': po.po_number, 'status': po.status, 'lines': rows,
            'receipts': [serialize_receipt(r) for r in po.goods_receipts]}


def check_invoice_match(invoice):
    """Three-way match when an invoice is approved (see the module docstring)."""
    settings = posting.organization_settings()
    threshold = settings.invoice_po_required_threshold if settings else None
    tolerance = Decimal(str(settings.match_tolerance_pct or 0)) if settings else Decimal('0')
    base_total = posting.money(Decimal(str(invoice.total_amount)) * Decimal(str(invoice.exchange_rate or 1)))
    required = threshold is not None and base_total >= posting.money(threshold)
    po = invoice.purchase_order
    if required and po is None:
        raise PostingError(f'Invoices from {posting.money(threshold)} need a purchase order and goods receipt', 409)
    if po is None:
        return
    if po.supplier_id != invoice.supplier_id:
        raise PostingError('The purchase order is for another supplier', 409)
    if po.currency_id != invoice.currency_id:
        raise PostingError('The invoice must be in the purchase order currency', 409)
    po_lines = {l.id: l for l in po.lines}
    for line in invoice.lines:
        if line.po_line_id is None:
            if required:
                raise PostingError(f'Invoice line {line.line_number} must name the purchase order line it bills', 409)
            continue
        po_line = po_lines.get(line.po_line_id)
        if po_line is None:
            raise PostingError(f'Invoice line {line.line_number} names a line of another purchase order', 409)
        quantity = Decimal(str(line.quantity or 0))
        if quantity <= 0:
            raise PostingError(f'Invoice line {line.line_number} needs the quantity billed')
        _, accepted = received_quantities(po_line.id)
        billed = billed_quantity(po_line.id, exclude_invoice_id=invoice.id)
        if billed + quantity > accepted:
            raise PostingError(f'Invoice line {line.line_number} bills {quantity} but only {accepted - billed} '
                               'received and accepted (goods receipt) remain', 409)
        unit_price = Decimal(str(line.amount)) / quantity
        limit = Decimal(str(po_line.unit_price)) * (1 + tolerance / 100)
        if unit_price > limit + Decimal('0.005'):
            raise PostingError(f'Invoice line {line.line_number}: unit price {posting.money(unit_price)} is above '
                               f'the purchase order price {po_line.unit_price}', 409)


# --------------------------------------------------------------------------- serializers
def serialize_threshold(r):
    return {'id': r.id, 'donor_id': r.donor_id, 'donor': r.donor.name if r.donor else None,
            'min_amount': float(r.min_amount), 'max_amount': float(r.max_amount) if r.max_amount is not None else None,
            'method': r.method, 'min_quotations': r.min_quotations, 'description': r.description,
            'is_active': r.is_active}


def serialize_pr(pr, with_lines=True):
    body = {'id': pr.id, 'pr_number': pr.pr_number, 'request_date': pr.request_date.isoformat(),
            'needed_by': pr.needed_by.isoformat() if pr.needed_by else None, 'project_id': pr.project_id,
            'project': pr.project.code if pr.project else None, 'org_unit_id': pr.org_unit_id,
            'currency': pr.currency.code if pr.currency else None, 'currency_id': pr.currency_id,
            'estimated_total': float(pr_total(pr)), 'justification': pr.justification, 'status': pr.status,
            'created_by': pr.created_by, 'approved_by': pr.approved_by,
            'approved_at': pr.approved_at.isoformat() if pr.approved_at else None, 'review_notes': pr.review_notes,
            'rfqs': [{'id': r.id, 'rfq_number': r.rfq_number, 'status': r.status} for r in pr.rfqs],
            'purchase_orders': [{'id': po.id, 'po_number': po.po_number, 'status': po.status} for po in
                                PurchaseOrder.query.filter_by(purchase_requisition_id=pr.id).all()]}
    if with_lines:
        body['lines'] = [{'id': l.id, 'line_number': l.line_number, 'description': l.description,
                          'quantity': float(l.quantity), 'estimated_unit_price': float(l.estimated_unit_price),
                          'estimated_total': float(posting.money(Decimal(str(l.quantity)) *
                                                                 Decimal(str(l.estimated_unit_price)))),
                          'account_id': l.account_id, 'budget_line_id': l.budget_line_id, 'grant_id': l.grant_id}
                         for l in pr.lines]
    return body


def serialize_quotation(q):
    return {'id': q.id, 'rfq_id': q.rfq_id, 'supplier_id': q.supplier_id,
            'supplier': q.supplier.name if q.supplier else None, 'quote_reference': q.quote_reference,
            'quote_date': q.quote_date.isoformat(), 'valid_until': q.valid_until.isoformat() if q.valid_until else None,
            'currency': q.currency.code if q.currency else None, 'total_amount': float(q.total_amount),
            'delivery_days': q.delivery_days, 'notes': q.notes, 'status': q.status,
            'lines': [{'requisition_line_id': l.requisition_line_id, 'unit_price': float(l.unit_price)}
                      for l in q.lines]}


def serialize_rfq(r):
    po = PurchaseOrder.query.filter(PurchaseOrder.quotation_id.in_([q.id for q in r.quotations] or [-1])).first()
    return {'id': r.id, 'rfq_number': r.rfq_number, 'requisition_id': r.requisition_id,
            'pr_number': r.requisition.pr_number, 'issue_date': r.issue_date.isoformat(),
            'closing_date': r.closing_date.isoformat() if r.closing_date else None, 'method': r.method,
            'min_quotations': r.min_quotations, 'status': r.status,
            'selection_justification': r.selection_justification, 'awarded_by': r.awarded_by,
            'quotation_count': len(r.quotations),
            'purchase_order': {'id': po.id, 'po_number': po.po_number} if po else None}


def serialize_receipt(r):
    return {'id': r.id, 'grn_number': r.grn_number, 'purchase_order_id': r.purchase_order_id,
            'receipt_date': r.receipt_date.isoformat(), 'received_by': r.received_by, 'notes': r.notes,
            'lines': [{'po_line_id': l.po_line_id, 'quantity_received': float(l.quantity_received),
                       'quantity_accepted': float(l.quantity_accepted), 'notes': l.notes} for l in r.lines]}
