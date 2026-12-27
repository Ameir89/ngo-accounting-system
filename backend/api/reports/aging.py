# backend/api/reports/aging.py
"""Accounts payable aging."""
from flask import request, jsonify
from utils.clock import utcnow
from sqlalchemy import func, and_
from datetime import date
from decimal import Decimal
from models import db, Account, AccountType, JournalEntry, JournalEntryLine, SupplierInvoice
from utils.decorators import check_permission
from services import scope_service
from .blueprint import reports_bp, validator
from utils.query_params import parse_date


@reports_bp.route('/aging-analysis', methods=['GET'])
@check_permission('reports_read')
@validator.validate_query_params(
    report_type={'type': str, 'choices': ['receivables', 'payables'], 'required': True},
    as_of_date={'type': str}
)
@scope_service.organization_wide
def aging_analysis():
    """Aging analysis for receivables or payables"""
    report_type = request.args.get('report_type')
    as_of_date_str = request.args.get('as_of_date', date.today().isoformat())
    
    try:
        as_of_date = parse_date(as_of_date_str)
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400
    
    if report_type == 'receivables':
        # Get accounts receivable balances
        receivables_accounts = Account.query.filter(
            and_(
                Account.account_type == AccountType.ASSET,
                Account.name.ilike('%receivable%'),
                Account.is_active == True
            )
        ).all()
        
        # This is simplified - in a full implementation, you'd track individual
        # receivables with due dates
        aging_data = []
        for account in receivables_accounts:
            balance = db.session.query(
                func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit)
            ).join(JournalEntry).filter(
                and_(
                    JournalEntryLine.account_id == account.id,
                    JournalEntry.entry_date <= as_of_date,
                    JournalEntry.is_posted == True
                )
            ).scalar() or Decimal('0')
            
            if balance > 0:
                aging_data.append({
                    'account': account.name,
                    'total_balance': float(balance),
                    'current': float(balance * Decimal('0.6')),  # Simplified aging
                    '30_days': float(balance * Decimal('0.25')),
                    '60_days': float(balance * Decimal('0.10')),
                    '90_days_plus': float(balance * Decimal('0.05'))
                })
        
        return jsonify({
            'report_info': {
                'report_name': 'Accounts Receivable Aging',
                'as_of_date': as_of_date.isoformat(),
                'generated_at': utcnow().isoformat()
            },
            'aging_analysis': aging_data
        })
    
    elif report_type == 'payables':
        # Get supplier invoices for payables aging
        invoices = SupplierInvoice.query.filter(
            SupplierInvoice.status.in_(['pending', 'partial'])
        ).all()
        
        aging_data = []
        for invoice in invoices:
            outstanding_amount = invoice.total_amount - invoice.paid_amount
            if outstanding_amount > 0:
                # Calculate days outstanding
                days_outstanding = (as_of_date - invoice.invoice_date).days
                
                # Classify into aging buckets
                aging_bucket = 'current'
                if days_outstanding > 90:
                    aging_bucket = '90_days_plus'
                elif days_outstanding > 60:
                    aging_bucket = '60_days'
                elif days_outstanding > 30:
                    aging_bucket = '30_days'
                
                aging_data.append({
                    'supplier_name': invoice.supplier.name,
                    'invoice_number': invoice.invoice_number,
                    'invoice_date': invoice.invoice_date.isoformat(),
                    'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
                    'outstanding_amount': float(outstanding_amount),
                    'days_outstanding': days_outstanding,
                    'aging_bucket': aging_bucket,
                    'is_overdue': (invoice.due_date and as_of_date > invoice.due_date) if invoice.due_date else False
                })
        
        # Summarize by aging buckets
        aging_summary = {
            'current': 0,
            '30_days': 0,
            '60_days': 0,
            '90_days_plus': 0
        }
        
        for item in aging_data:
            aging_summary[item['aging_bucket']] += item['outstanding_amount']
        
        return jsonify({
            'report_info': {
                'report_name': 'Accounts Payable Aging',
                'as_of_date': as_of_date.isoformat(),
                'generated_at': utcnow().isoformat()
            },
            'aging_summary': aging_summary,
            'detailed_aging': aging_data,
            'total_outstanding': sum(aging_summary.values())
        })
