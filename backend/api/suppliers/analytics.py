# backend/api/suppliers/analytics.py
"""Supplier analytics summary."""
from datetime import date
from decimal import Decimal
from flask import jsonify
from models import Payment, PurchaseOrder, Supplier, SupplierInvoice, db
from sqlalchemy import and_, func
from utils.clock import utcnow
from utils.decorators import check_permission
from .blueprint import suppliers_bp


@suppliers_bp.route('/analytics/summary', methods=['GET'])
@check_permission('supplier_read')
def get_suppliers_analytics():
    """Get comprehensive supplier analytics"""
    
    # Overall statistics
    total_suppliers = Supplier.query.count()
    active_suppliers = Supplier.query.filter_by(is_active=True).count()
    
    # Financial summary
    total_orders_amount = db.session.query(func.sum(PurchaseOrder.total_amount)).scalar() or Decimal('0')
    total_invoices_amount = db.session.query(func.sum(SupplierInvoice.total_amount)).scalar() or Decimal('0')
    total_paid_amount = db.session.query(func.sum(SupplierInvoice.paid_amount)).scalar() or Decimal('0')
    outstanding_balance = total_invoices_amount - total_paid_amount
    
    # Top suppliers by purchase volume
    top_suppliers = db.session.query(
        Supplier.name,
        func.sum(PurchaseOrder.total_amount).label('total_purchases')
    ).join(PurchaseOrder).group_by(Supplier.name).order_by(
        func.sum(PurchaseOrder.total_amount).desc()
    ).limit(10).all()
    
    # Overdue invoices
    overdue_invoices = db.session.query(func.count(SupplierInvoice.id)).filter(
        and_(
            SupplierInvoice.due_date < date.today(),
            SupplierInvoice.status == 'pending'
        )
    ).scalar() or 0
    
    overdue_amount = db.session.query(
        func.sum(SupplierInvoice.total_amount - SupplierInvoice.paid_amount)
    ).filter(
        and_(
            SupplierInvoice.due_date < date.today(),
            SupplierInvoice.status == 'pending'
        )
    ).scalar() or Decimal('0')
    
    # Recent activity
    recent_orders = PurchaseOrder.query.order_by(
        PurchaseOrder.created_at.desc()
    ).limit(5).all()
    
    recent_payments = Payment.query.join(SupplierInvoice).order_by(
        Payment.created_at.desc()
    ).limit(5).all()
    
    return jsonify({
        'overview': {
            'total_suppliers': total_suppliers,
            'active_suppliers': active_suppliers,
            'inactive_suppliers': total_suppliers - active_suppliers
        },
        'financial_summary': {
            'total_orders_amount': float(total_orders_amount),
            'total_invoices_amount': float(total_invoices_amount),
            'total_paid_amount': float(total_paid_amount),
            'outstanding_balance': float(outstanding_balance),
            'payment_ratio': (float(total_paid_amount) / float(total_invoices_amount) * 100) if total_invoices_amount > 0 else 0
        },
        'top_suppliers': [
            {
                'name': supplier.name,
                'total_purchases': float(supplier.total_purchases)
            }
            for supplier in top_suppliers
        ],
        'overdue_invoices': {
            'count': overdue_invoices,
            'total_amount': float(overdue_amount)
        },
        'recent_activity': {
            'recent_orders': [
                {
                    'po_number': order.po_number,
                    'supplier_name': order.supplier.name,
                    'amount': float(order.total_amount),
                    'order_date': order.order_date.isoformat()
                }
                for order in recent_orders
            ],
            'recent_payments': [
                {
                    'payment_number': payment.payment_number,
                    'supplier_name': payment.invoice.supplier.name,
                    'amount': float(payment.amount),
                    'payment_date': payment.payment_date.isoformat()
                }
                for payment in recent_payments
            ]
        },
        'generated_at': utcnow().isoformat()
    })
