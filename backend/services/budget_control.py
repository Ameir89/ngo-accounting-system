# backend/services/budget_control.py
"""Budget availability and the spending check (G19, basic).

    available = budgeted - actual - committed

* actual: services.actuals_service.budget_actual for the line.
* committed: purchase order lines tagged with the budget line, on purchase
  orders that are approved / ordered / received, less the share of the PO
  already invoiced (approved invoices linked to the PO), in base currency.

The check runs when a document that spends is approved or posted (journal
entry, supplier invoice, payment voucher, purchase order approval) for its
lines tagged with a budget line. The organization setting
budget_control_mode decides: 'off' (no check), 'warn' (the action goes
through and the response carries warnings) or 'block' (refused with 409).
Untagged spending is not checked.
"""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func

from models import db, BudgetLine, PurchaseOrder, PurchaseOrderLine, SupplierInvoice
from services import posting_service as posting
from services.actuals_service import budget_actual
from services.posting_service import PostingError

COMMITTING_PO_STATUSES = ('approved', 'ordered', 'partially_received', 'received')
INVOICED_STATUSES = ('pending', 'partial', 'paid')


def control_mode():
    settings = posting.organization_settings()
    mode = settings.budget_control_mode if settings else 'warn'
    return mode if mode in ('off', 'warn', 'block') else 'warn'


def _po_rate(po):
    rate = posting.rate_for(po.currency, po.order_date) if po.currency else Decimal('1')
    return rate or Decimal('1')


def po_open_fraction(po):
    """Share of a purchase order not yet invoiced (0..1)."""
    total = Decimal(str(po.total_amount or 0))
    if total <= 0:
        return Decimal('0')
    invoiced = db.session.query(func.coalesce(func.sum(SupplierInvoice.total_amount), 0)).filter(
        SupplierInvoice.purchase_order_id == po.id, SupplierInvoice.status.in_(INVOICED_STATUSES)
    ).scalar()
    return max(Decimal('0'), Decimal('1') - Decimal(str(invoiced)) / total)


def committed(budget_line_id, exclude_po_id=None):
    rows = db.session.query(PurchaseOrderLine, PurchaseOrder).join(
        PurchaseOrder, PurchaseOrderLine.purchase_order_id == PurchaseOrder.id
    ).filter(
        PurchaseOrderLine.budget_line_id == budget_line_id,
        PurchaseOrder.status.in_(COMMITTING_PO_STATUSES),
    ).all()
    total = Decimal('0')
    for line, po in rows:
        if exclude_po_id is not None and po.id == exclude_po_id:
            continue
        total += Decimal(str(line.total_amount or 0)) * _po_rate(po) * po_open_fraction(po)
    return posting.money(total)


def availability(budget_line, exclude_po_id=None):
    budgeted = posting.money(budget_line.budgeted_amount)
    actual = budget_actual(budget_line.budget, budget_line)
    commitment = committed(budget_line.id, exclude_po_id=exclude_po_id)
    return {
        'budget_line_id': budget_line.id,
        'budget_id': budget_line.budget_id,
        'account_id': budget_line.account_id,
        'budgeted': float(budgeted),
        'actual': float(actual),
        'committed': float(commitment),
        'available': float(budgeted - actual - commitment),
    }


def check_spending(items, exclude_po_id=None, already_in_actuals=False):
    """items: iterable of (budget_line_id, base_amount). Returns warnings (list).

    already_in_actuals: the amounts are already counted in the actuals (the
    entry was posted in the same transaction); the check then only asks
    whether the line is overspent.
    """
    mode = control_mode()
    if mode == 'off':
        return []
    per_line = defaultdict(Decimal)
    for budget_line_id, amount in items:
        if budget_line_id is not None:
            per_line[budget_line_id] += Decimal(str(amount))
    issues = []
    for budget_line_id, amount in per_line.items():
        line = db.session.get(BudgetLine, budget_line_id)
        if line is None:
            continue
        status = availability(line, exclude_po_id=exclude_po_id)
        remaining = Decimal(str(status['available'])) - (Decimal('0') if already_in_actuals else amount)
        if remaining < 0:
            issues.append({**status, 'requested': float(amount), 'shortfall': float(-remaining),
                           'message': f'Budget line {budget_line_id} is short by {float(-remaining):,.2f}'})
    if issues and mode == 'block':
        raise PostingError('Over budget: ' + '; '.join(i['message'] for i in issues), 409)
    return issues
