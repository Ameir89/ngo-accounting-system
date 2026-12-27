# backend/api/suppliers/payments.py
"""Payments against supplier invoices."""
from decimal import Decimal, InvalidOperation
from flask import g, jsonify, request
from models import BankAccount, Payment, SupplierInvoice, db
from services import ap_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission
from .blueprint import suppliers_bp
from .invoices import _optional_id, _parse_date


@suppliers_bp.route('/invoices/<int:invoice_id>/payments', methods=['POST'])
@check_permission('payment_create')
def record_payment(invoice_id):
    """Pay an approved invoice: Dr accounts payable, Cr bank (realized FX difference booked)."""
    invoice = db.get_or_404(SupplierInvoice, invoice_id)
    data = request.get_json(silent=True) or {}
    try:
        if not data.get('payment_date') or not data.get('amount'):
            raise PostingError('Missing required fields: payment_date, amount')
        payment_date = _parse_date(data['payment_date'], 'payment date')
        bank_account = db.session.get(BankAccount, _optional_id(data.get('bank_account_id'), 'bank_account_id')) \
            if data.get('bank_account_id') else None
        try:
            amount = Decimal(str(data['amount']))
        except (InvalidOperation, ValueError):
            raise PostingError('Invalid payment amount')
        payment = ap_service.record_payment(
            invoice, bank_account, amount, payment_date, g.current_user,
            exchange_rate=data.get('exchange_rate'), payment_method=data.get('payment_method'),
            reference_number=data.get('reference_number'), notes=data.get('notes'))
    except PostingError as error:
        db.session.rollback()
        return jsonify({'message': error.message}), error.status
    log_audit_trail('payments', payment.id, 'INSERT', new_values={
        'payment_number': payment.payment_number, 'invoice_id': payment.invoice_id,
        'amount': str(payment.amount), 'journal_entry_id': payment.journal_entry_id}, commit=False)
    db.session.commit()

    return jsonify({
        'payment': {
            'id': payment.id,
            'payment_number': payment.payment_number,
            'amount': float(payment.amount),
            'payment_date': payment.payment_date.isoformat(),
            'payment_method': payment.payment_method,
            'bank_account_id': payment.bank_account_id,
            'journal_entry_id': payment.journal_entry_id,
        },
        'invoice': {
            'id': invoice.id,
            'total_amount': float(invoice.total_amount),
            'paid_amount': float(invoice.paid_amount),
            'outstanding_balance': float(invoice.total_amount - invoice.paid_amount),
            'status': invoice.status
        },
        'message': 'Payment recorded successfully'
    }), 201


@suppliers_bp.route('/invoices/<int:invoice_id>/payments', methods=['GET'])
@check_permission('payment_read')
def get_invoice_payments(invoice_id):
    """Get all payments for an invoice"""
    invoice = db.get_or_404(SupplierInvoice, invoice_id)
    
    payments = Payment.query.filter_by(invoice_id=invoice_id).order_by(
        Payment.payment_date.desc()
    ).all()
    
    payments_data = []
    for payment in payments:
        payments_data.append({
            'id': payment.id,
            'payment_number': payment.payment_number,
            'payment_date': payment.payment_date.isoformat(),
            'amount': float(payment.amount),
            'payment_method': payment.payment_method,
            'reference_number': payment.reference_number,
            'notes': payment.notes,
            'created_at': payment.created_at.isoformat()
        })
    
    return jsonify({
        'invoice': {
            'id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'supplier_name': invoice.supplier.name,
            'total_amount': float(invoice.total_amount),
            'paid_amount': float(invoice.paid_amount),
            'outstanding_balance': float(invoice.total_amount - invoice.paid_amount)
        },
        'payments': payments_data,
        'total_payments': len(payments_data),
        'total_paid': float(invoice.paid_amount)
    })
