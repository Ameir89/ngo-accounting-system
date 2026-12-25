# backend/services/ap_service.py
"""Accounts payable postings (G17).

Invoice approval (draft -> pending):
    Dr each invoice line account (expense or asset, with its dimensions)
    Cr accounts payable (ap_account_code, default 2110)
Payment:
    Dr accounts payable  at the invoice rate (the value it was booked at)
    Cr bank              at the payment rate
    the base difference is a realized FX gain or loss.

So the accounts payable balance in the ledger equals the open balances of
approved invoices, which /suppliers/reconciliation/ap shows side by side.
Invoices recorded before these postings existed (no journal entry) are
listed there separately.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func

from models import db, Account, AccountType, JournalEntry, JournalEntryLine, Payment, SupplierInvoice
from services import attachment_service, budget_control
from services import posting_service as posting
from services.posting_service import PostingError
from utils.numbering import next_number

OPEN_STATUSES = ('pending', 'partial')


def ap_account():
    settings = posting.organization_settings()
    code = settings.ap_account_code if settings else '2110'
    account = posting.account_by_code(code)
    if account is None or account.account_type != AccountType.LIABILITY:
        raise PostingError(f'Accounts payable account {code} is missing or is not a liability; '
                           'set ap_account_code in the organization settings', 409)
    return account


def fx_accounts():
    settings = posting.organization_settings()
    gain = posting.account_by_code(settings.fx_gain_account_code if settings else '4400')
    loss = posting.account_by_code(settings.fx_loss_account_code if settings else '5600')
    if gain is None or loss is None:
        raise PostingError('FX gain/loss accounts are not set up', 409)
    return gain, loss


def approve_invoice(invoice, user):
    """Post the invoice to the ledger. Returns budget warnings."""
    if invoice.status != 'draft':
        raise PostingError(f'Only draft invoices can be approved; this invoice is {invoice.status}', 409)
    posting.check_reviewer_id(invoice.created_by, user, 'approve')
    if not invoice.lines:
        raise PostingError('The invoice has no lines to post')
    lines_total = sum((posting.money(l.amount) for l in invoice.lines), Decimal('0'))
    if lines_total != posting.money(invoice.total_amount):
        raise PostingError('Invoice lines do not add up to the invoice total')
    rate = Decimal(str(invoice.exchange_rate or 1))
    from services import approval_service, procurement_service
    approval_service.authorize(
        'supplier_invoice', posting.money(invoice.total_amount * rate), user, 'supplier_invoices', invoice.id,
        org_unit_id=approval_service.document_unit(
            [l.project_id for l in invoice.lines] + [invoice.purchase_order.project_id if invoice.purchase_order else None]),
        preparer_id=invoice.created_by)
    procurement_service.check_invoice_match(invoice)
    attachment_service.require('supplier_invoice', invoice.id, invoice.total_amount * rate)
    warnings = budget_control.check_spending(
        [(l.budget_line_id, posting.money(l.amount * rate)) for l in invoice.lines],
        exclude_po_id=invoice.purchase_order_id)

    payable = ap_account()
    supplier = invoice.supplier
    lines = [{
        'account_id': l.account_id, 'debit_amount': l.amount, 'credit_amount': 0,
        'description': l.description or f'{supplier.name} {invoice.invoice_number}',
        'cost_center_id': l.cost_center_id, 'project_id': l.project_id, 'grant_id': l.grant_id,
        'activity_id': l.activity_id, 'budget_line_id': l.budget_line_id,
    } for l in invoice.lines]
    lines.append({'account_id': payable.id, 'debit_amount': 0, 'credit_amount': invoice.total_amount,
                  'description': f'Payable {supplier.name} {invoice.invoice_number}'})
    entry = posting.create_system_entry(
        invoice.invoice_date, f'Supplier invoice {invoice.invoice_number} - {supplier.name}', lines, user,
        source='supplier_invoice', reference_number=f'INV:{invoice.id}',
        currency=invoice.currency, exchange_rate=rate, commit=False)
    warnings = warnings + list(getattr(entry, 'posting_warnings', None) or [])
    invoice.journal_entry_id = entry.id
    invoice.status = 'pending'
    invoice.approved_by = user.id
    invoice.approved_at = datetime.utcnow()
    return warnings


def record_payment(invoice, bank_account, amount, payment_date, user, exchange_rate=None,
                   payment_method=None, reference_number=None, notes=None):
    if invoice.status not in OPEN_STATUSES:
        raise PostingError(f'Only approved, unpaid invoices can be paid; this invoice is {invoice.status}', 409)
    if invoice.journal_entry_id is None:
        raise PostingError('This invoice was recorded before ledger posting existed; '
                           'record its payment with a payment voucher', 409)
    if bank_account is None or not bank_account.is_active:
        raise PostingError('bank_account_id is required and must be an active bank account')
    if bank_account.currency_id != invoice.currency_id:
        raise PostingError('Pay from a bank account in the invoice currency')
    amount = posting.money(amount)
    outstanding = posting.money(invoice.total_amount) - posting.money(invoice.paid_amount)
    if amount <= 0:
        raise PostingError('Invalid payment amount')
    if amount > outstanding:
        raise PostingError(f'Payment amount exceeds outstanding balance ({outstanding})')

    if posting.is_base(invoice.currency):
        rate = Decimal('1')
    elif exchange_rate not in (None, ''):
        rate = Decimal(str(exchange_rate))
    else:
        rate = posting.rate_for(invoice.currency, payment_date)
    if rate is None or rate <= 0:
        raise PostingError(f'No exchange rate for {invoice.currency.code} on {payment_date.isoformat()}')

    invoice_rate = Decimal(str(invoice.exchange_rate or 1))
    carried = posting.money(amount * invoice_rate)
    paid = posting.money(amount * rate)
    payable = ap_account()
    lines = [
        {'account_id': payable.id, 'debit_amount': amount, 'credit_amount': 0,
         'base_debit': carried, 'base_credit': 0, 'description': f'Payment {invoice.invoice_number}'},
        {'account_id': bank_account.account_id, 'debit_amount': 0, 'credit_amount': amount,
         'base_debit': 0, 'base_credit': paid, 'description': f'Payment {invoice.invoice_number}'},
    ]
    difference = paid - carried
    if difference:
        gain, loss = fx_accounts()
        if difference > 0:
            lines.append({'account_id': loss.id, 'debit_amount': 0, 'credit_amount': 0,
                          'base_debit': difference, 'base_credit': 0, 'description': 'Realized FX loss'})
        else:
            lines.append({'account_id': gain.id, 'debit_amount': 0, 'credit_amount': 0,
                          'base_debit': 0, 'base_credit': -difference, 'description': 'Realized FX gain'})

    number = next_number(Payment.payment_number, 'PAY', 6)
    entry = posting.create_system_entry(
        payment_date, f'Payment {number} - {invoice.supplier.name} {invoice.invoice_number}', lines, user,
        source='supplier_payment', reference_number=f'PAY:{number}',
        currency=invoice.currency, exchange_rate=rate, commit=False)
    payment = Payment(
        payment_number=number, invoice_id=invoice.id, payment_date=payment_date, amount=amount,
        payment_method=payment_method or 'bank_transfer', reference_number=reference_number, notes=notes,
        bank_account_id=bank_account.id, exchange_rate=rate, journal_entry_id=entry.id, created_by=user.id)
    db.session.add(payment)
    invoice.paid_amount = posting.money(invoice.paid_amount) + amount
    invoice.status = 'paid' if invoice.paid_amount >= posting.money(invoice.total_amount) else 'partial'
    db.session.flush()
    return payment


def ap_reconciliation(as_of_date):
    """Ledger balance of the AP account vs open balances of posted invoices (base currency)."""
    payable = ap_account()
    ledger = db.session.query(
        func.coalesce(func.sum(JournalEntryLine.base_credit - JournalEntryLine.base_debit), 0)
    ).join(JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id).filter(
        JournalEntryLine.account_id == payable.id, JournalEntry.is_posted.is_(True),
        JournalEntry.entry_date <= as_of_date).scalar()
    ledger = posting.money(ledger)

    posted = SupplierInvoice.query.filter(SupplierInvoice.journal_entry_id.isnot(None),
                                          SupplierInvoice.invoice_date <= as_of_date).all()
    open_total = Decimal('0')
    by_supplier = {}
    for invoice in posted:
        paid = sum((posting.money(p.amount) for p in invoice.payments if p.payment_date <= as_of_date),
                   Decimal('0'))
        outstanding = posting.money(invoice.total_amount) - paid
        if outstanding == 0:
            continue
        base = posting.money(outstanding * Decimal(str(invoice.exchange_rate or 1)))
        open_total += base
        row = by_supplier.setdefault(invoice.supplier_id, {'supplier_id': invoice.supplier_id,
                                                           'supplier_name': invoice.supplier.name,
                                                           'open_invoices': 0, 'open_balance': Decimal('0')})
        row['open_invoices'] += 1
        row['open_balance'] += base
    legacy = SupplierInvoice.query.filter(SupplierInvoice.journal_entry_id.is_(None),
                                          SupplierInvoice.status.in_(OPEN_STATUSES)).all()
    return {
        'as_of_date': as_of_date.isoformat(),
        'ap_account': {'id': payable.id, 'code': payable.code, 'name': payable.name},
        'ledger_balance': float(ledger),
        'open_invoices_balance': float(open_total),
        'difference': float(ledger - open_total),
        'reconciled': ledger == open_total,
        'by_supplier': [{**r, 'open_balance': float(r['open_balance'])} for r in by_supplier.values()],
        'unposted_legacy_invoices': [{'id': i.id, 'invoice_number': i.invoice_number,
                                      'supplier_name': i.supplier.name,
                                      'outstanding': float(posting.money(i.total_amount) - posting.money(i.paid_amount))}
                                     for i in legacy],
    }
