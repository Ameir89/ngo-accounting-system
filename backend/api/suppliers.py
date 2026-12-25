# backend/api/suppliers.py - Complete Suppliers & Procurement Management API
from flask import Blueprint, request, jsonify, g
from flask_jwt_extended import jwt_required
from sqlalchemy import or_, func, and_
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from models import (
    db, Supplier, PurchaseOrder, PurchaseOrderLine, SupplierInvoice, SupplierInvoiceLine,
    Payment, Currency, Project, Account, AccountType, BankAccount, CostCenter, BudgetLine,
    JournalEntry, JournalEntryLine
)
from services import ap_service, approval_service, attachment_service, budget_control, dimensions as dimension_rules
from services import posting_service as posting
from services.posting_service import PostingError
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.query_params import parse_bool
from utils.request_validator import RequestValidator
from services.audit_service import log_audit_trail
from utils.numbering import next_number

suppliers_bp = Blueprint('suppliers', __name__)
validator = RequestValidator()

# ============================================================================
# SUPPLIERS MANAGEMENT
# ============================================================================

def _serialize_supplier(supplier):
    total_orders = PurchaseOrder.query.filter_by(supplier_id=supplier.id).count()
    pending_orders = PurchaseOrder.query.filter_by(supplier_id=supplier.id, status='pending').count()
    total_invoices = SupplierInvoice.query.filter_by(supplier_id=supplier.id).count()
    total_purchases = db.session.query(func.sum(PurchaseOrder.total_amount)).filter_by(
        supplier_id=supplier.id
    ).scalar() or Decimal('0')
    outstanding_balance = db.session.query(
        func.sum(SupplierInvoice.total_amount - SupplierInvoice.paid_amount)
    ).filter_by(supplier_id=supplier.id, status='pending').scalar() or Decimal('0')
    return {
        'id': supplier.id,
        'supplier_number': supplier.supplier_number,
        'name': supplier.name,
        'name_ar': supplier.name_ar,
        'contact_info': {
            'contact_person': supplier.contact_person,
            'email': supplier.email,
            'phone': supplier.phone,
            'address': supplier.address
        },
        'business_info': {
            'tax_number': supplier.tax_number,
            'payment_terms': supplier.payment_terms
        },
        'statistics': {
            'total_orders': total_orders,
            'pending_orders': pending_orders,
            'total_invoices': total_invoices,
            'total_purchases': float(total_purchases),
            'outstanding_balance': float(outstanding_balance)
        },
        'is_active': supplier.is_active,
        'created_at': supplier.created_at.isoformat() if supplier.created_at else None
    }


@suppliers_bp.route('/<int:supplier_id>', methods=['GET'])
@check_permission('supplier_read')
def get_supplier(supplier_id):
    supplier = db.session.get(Supplier, supplier_id)
    if supplier is None:
        return jsonify({'message': 'Supplier not found'}), 404
    return jsonify(_serialize_supplier(supplier))


@suppliers_bp.route('', methods=['GET'])
@check_permission('supplier_read')
@validator.validate_query_params(
    page={'type': int, 'min': 1},
    per_page={'type': int, 'min': 1, 'max': 100},
    search={'type': str},
    is_active={'type': bool}
)
def get_suppliers():
    """Get list of suppliers with comprehensive information"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search')
    is_active = request.args.get('is_active')
    
    query = Supplier.query
    
    # Apply filters
    if search:
        query = query.filter(or_(
            Supplier.name.ilike(f'%{search}%'),
            Supplier.supplier_number.ilike(f'%{search}%'),
            Supplier.email.ilike(f'%{search}%'),
            Supplier.contact_person.ilike(f'%{search}%')
        ))
    
    if is_active is not None:
        query = query.filter(Supplier.is_active == parse_bool(is_active))
    
    suppliers = query.order_by(Supplier.supplier_number).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    suppliers_data = [_serialize_supplier(supplier) for supplier in suppliers.items]
    
    return jsonify({
        'suppliers': suppliers_data,
        'pagination': {
            'total': suppliers.total,
            'pages': suppliers.pages,
            'current_page': page,
            'per_page': per_page,
            'has_next': suppliers.has_next,
            'has_prev': suppliers.has_prev
        }
    })

@suppliers_bp.route('', methods=['POST'])
@check_permission('supplier_create')
def create_supplier():
    """Create a new supplier with comprehensive validation"""
    data = request.get_json()
    
    # Validate required fields
    required_fields = ['name', 'email']
    missing_fields = [field for field in required_fields if not data.get(field)]
    if missing_fields:
        return jsonify({
            'message': 'Missing required fields',
            'missing_fields': missing_fields
        }), 400
    
    # Validate email format
    import re
    email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if not re.match(email_pattern, data['email']):
        return jsonify({'message': 'Invalid email format'}), 400
    
    # Check for duplicate email
    if Supplier.query.filter_by(email=data['email']).first():
        return jsonify({'message': 'Supplier with this email already exists'}), 400
    
    # Generate supplier number
    supplier_number = next_number(Supplier.supplier_number, 'SUP', 6)
    
    try:
        supplier = Supplier(
            supplier_number=supplier_number,
            name=data['name'],
            name_ar=data.get('name_ar'),
            contact_person=data.get('contact_person'),
            email=data['email'],
            phone=data.get('phone'),
            address=data.get('address'),
            tax_number=data.get('tax_number'),
            payment_terms=data.get('payment_terms', '30 days')
        )
        
        db.session.add(supplier)
        db.session.commit()
        
        log_audit_trail('suppliers', supplier.id, 'INSERT', new_values={
            'supplier_number': supplier.supplier_number,
            'name': supplier.name,
            'email': supplier.email
        })
        
        return jsonify({
            'id': supplier.id,
            'supplier_number': supplier.supplier_number,
            'name': supplier.name,
            'email': supplier.email,
            'message': 'Supplier created successfully'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to create supplier',
            'request_id': internal_error_reference(e)
        }), 500

@suppliers_bp.route('/<int:supplier_id>', methods=['PUT'])
@check_permission('supplier_update')
def update_supplier(supplier_id):
    """Update supplier information"""
    supplier = Supplier.query.get_or_404(supplier_id)
    
    old_values = {
        'name': supplier.name,
        'email': supplier.email,
        'contact_person': supplier.contact_person,
        'phone': supplier.phone,
        'payment_terms': supplier.payment_terms
    }
    
    data = request.get_json()
    
    # Validate email if provided
    if 'email' in data and data['email']:
        import re
        email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        if not re.match(email_pattern, data['email']):
            return jsonify({'message': 'Invalid email format'}), 400
        
        # Check for duplicate email (excluding current supplier)
        existing_supplier = Supplier.query.filter(
            Supplier.email == data['email'],
            Supplier.id != supplier_id
        ).first()
        if existing_supplier:
            return jsonify({'message': 'Email already exists for another supplier'}), 400
    
    # Update fields
    updatable_fields = [
        'name', 'name_ar', 'contact_person', 'email', 'phone', 
        'address', 'tax_number', 'payment_terms', 'is_active'
    ]
    
    for field in updatable_fields:
        if field in data:
            setattr(supplier, field, data[field])
    
    try:
        db.session.commit()
        
        new_values = {
            'name': supplier.name,
            'email': supplier.email,
            'contact_person': supplier.contact_person,
            'phone': supplier.phone,
            'payment_terms': supplier.payment_terms
        }
        
        log_audit_trail('suppliers', supplier.id, 'UPDATE', 
                       old_values=old_values, new_values=new_values)
        
        return jsonify({
            'id': supplier.id,
            'supplier_number': supplier.supplier_number,
            'name': supplier.name,
            'message': 'Supplier updated successfully'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to update supplier',
            'request_id': internal_error_reference(e)
        }), 500

@suppliers_bp.route('/<int:supplier_id>', methods=['DELETE'])
@check_permission('supplier_delete')
def delete_supplier(supplier_id):
    """Soft delete supplier"""
    supplier = Supplier.query.get_or_404(supplier_id)
    
    # Check if supplier has pending orders or invoices
    pending_orders = PurchaseOrder.query.filter_by(supplier_id=supplier_id, status='pending').count()
    pending_invoices = SupplierInvoice.query.filter_by(supplier_id=supplier_id, status='pending').count()
    
    if pending_orders > 0 or pending_invoices > 0:
        return jsonify({
            'message': 'Cannot delete supplier with pending orders or invoices',
            'pending_orders': pending_orders,
            'pending_invoices': pending_invoices
        }), 400
    
    old_values = {
        'supplier_number': supplier.supplier_number,
        'name': supplier.name,
        'is_active': supplier.is_active
    }
    
    try:
        # Soft delete
        supplier.is_active = False
        db.session.commit()
        
        log_audit_trail('suppliers', supplier.id, 'DELETE', old_values=old_values)
        
        return jsonify({'message': 'Supplier deleted successfully'})
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to delete supplier',
            'request_id': internal_error_reference(e)
        }), 500

# ============================================================================
# PURCHASE ORDERS MANAGEMENT
# ============================================================================

@suppliers_bp.route('/<int:supplier_id>/purchase-orders', methods=['GET'])
@check_permission('supplier_read')
def get_supplier_purchase_orders(supplier_id):
    """Get all purchase orders for a supplier"""
    supplier = Supplier.query.get_or_404(supplier_id)
    
    orders = PurchaseOrder.query.filter_by(supplier_id=supplier_id).order_by(
        PurchaseOrder.order_date.desc()
    ).all()
    
    orders_data = []
    for order in orders:
        orders_data.append({
            'id': order.id,
            'po_number': order.po_number,
            'created_by': order.created_by,
            'order_date': order.order_date.isoformat(),
            'delivery_date': order.delivery_date.isoformat() if order.delivery_date else None,
            'total_amount': float(order.total_amount),
            'currency_code': order.currency.code,
            'status': order.status,
            'notes': order.notes,
            'lines_count': len(order.lines),
            'created_at': order.created_at.isoformat()
        })
    
    return jsonify({
        'supplier': {
            'id': supplier.id,
            'supplier_number': supplier.supplier_number,
            'name': supplier.name
        },
        'purchase_orders': orders_data,
        'total_orders': len(orders_data)
    })

@suppliers_bp.route('/purchase-orders', methods=['POST'])
@check_permission('purchase_order_create')
def create_purchase_order():
    """Create a new purchase order"""
    data = request.get_json()
    
    # Validate required fields
    required_fields = ['supplier_id', 'order_date', 'lines']
    missing_fields = [field for field in required_fields if not data.get(field)]
    if missing_fields:
        return jsonify({
            'message': 'Missing required fields',
            'missing_fields': missing_fields
        }), 400
    
    # Validate supplier
    supplier = Supplier.query.get(data['supplier_id'])
    if not supplier or not supplier.is_active:
        return jsonify({'message': 'Invalid or inactive supplier'}), 400
    
    # Validate date
    try:
        order_date = datetime.strptime(data['order_date'], '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'message': 'Invalid order date format. Use YYYY-MM-DD'}), 400
    
    delivery_date = None
    if data.get('delivery_date'):
        try:
            delivery_date = datetime.strptime(data['delivery_date'], '%Y-%m-%d').date()
            if delivery_date <= order_date:
                return jsonify({'message': 'Delivery date must be after order date'}), 400
        except ValueError:
            return jsonify({'message': 'Invalid delivery date format. Use YYYY-MM-DD'}), 400
    
    # Validate lines
    if not data['lines'] or len(data['lines']) == 0:
        return jsonify({'message': 'Purchase order must have at least one line'}), 400
    
    # Validate currency (default: the base currency of the settings)
    currency = Currency.query.get(data['currency_id']) if data.get('currency_id') else posting.base_currency()
    if not currency:
        return jsonify({'message': 'Invalid currency'}), 400
    currency_id = currency.id

    # Commitment dimensions of the lines (G19)
    for number, line_data in enumerate(data['lines'], start=1):
        if line_data.get('budget_line_id'):
            budget_line = db.session.get(BudgetLine, line_data['budget_line_id'])
            if budget_line is None or budget_line.budget.status != 'approved':
                return jsonify({'message': f'Line {number}: budget line not found or its budget is not approved'}), 400
            if line_data.get('account_id') and int(line_data['account_id']) != budget_line.account_id:
                return jsonify({'message': f'Line {number}: the budget line is for another account'}), 400
            line_data['account_id'] = budget_line.account_id
        if line_data.get('account_id') and not db.session.get(Account, line_data['account_id']):
            return jsonify({'message': f'Line {number}: account not found'}), 400
    if data.get('project_id') and not db.session.get(Project, data['project_id']):
        return jsonify({'message': 'Project not found'}), 400
    
    # Generate PO number
    year_month = order_date.strftime('%Y%m')
    po_number = next_number(PurchaseOrder.po_number, f'PO{year_month}', 4)
    
    try:
        # Create purchase order
        purchase_order = PurchaseOrder(
            po_number=po_number,
            supplier_id=data['supplier_id'],
            order_date=order_date,
            delivery_date=delivery_date,
            currency_id=currency_id,
            status='pending',
            notes=data.get('notes'),
            project_id=data.get('project_id') or None,
            created_by=g.current_user.id,
        )
        
        db.session.add(purchase_order)
        db.session.flush()  # Get the ID
        
        # Create purchase order lines
        total_amount = Decimal('0')
        line_number = 1
        
        for line_data in data['lines']:
            if not line_data.get('description') or not line_data.get('quantity') or not line_data.get('unit_price'):
                return jsonify({'message': f'Line {line_number}: description, quantity, and unit_price are required'}), 400
            
            quantity = Decimal(str(line_data['quantity']))
            unit_price = Decimal(str(line_data['unit_price']))
            line_total = quantity * unit_price
            
            po_line = PurchaseOrderLine(
                purchase_order_id=purchase_order.id,
                description=line_data['description'],
                quantity=quantity,
                unit_price=unit_price,
                total_amount=line_total,
                line_number=line_number,
                account_id=line_data.get('account_id') or None,
                budget_line_id=line_data.get('budget_line_id') or None,
            )
            
            db.session.add(po_line)
            total_amount += line_total
            line_number += 1
        
        # Update total amount
        purchase_order.total_amount = total_amount
        
        db.session.commit()
        
        log_audit_trail('purchase_orders', purchase_order.id, 'INSERT', new_values={
            'po_number': purchase_order.po_number,
            'supplier_id': purchase_order.supplier_id,
            'total_amount': float(purchase_order.total_amount)
        })
        
        return jsonify({
            'id': purchase_order.id,
            'po_number': purchase_order.po_number,
            'created_by': purchase_order.created_by,
            'supplier_name': supplier.name,
            'total_amount': float(purchase_order.total_amount),
            'currency_code': currency.code,
            'status': purchase_order.status,
            'message': 'Purchase order created successfully'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to create purchase order',
            'request_id': internal_error_reference(e)
        }), 500

@suppliers_bp.route('/purchase-orders/<int:po_id>', methods=['GET'])
@check_permission('purchase_order_read')
def get_purchase_order(po_id):
    """Get detailed purchase order information"""
    po = PurchaseOrder.query.get_or_404(po_id)
    
    lines_data = []
    for line in po.lines:
        lines_data.append({
            'id': line.id,
            'description': line.description,
            'quantity': float(line.quantity),
            'unit_price': float(line.unit_price),
            'total_amount': float(line.total_amount),
            'line_number': line.line_number,
            'account_id': line.account_id,
            'budget_line_id': line.budget_line_id,
        })
    
    return jsonify({
        'purchase_order': {
            'id': po.id,
            'po_number': po.po_number,
            'created_by': po.created_by,
            'supplier': {
                'id': po.supplier.id,
                'name': po.supplier.name,
                'supplier_number': po.supplier.supplier_number
            },
            'order_date': po.order_date.isoformat(),
            'delivery_date': po.delivery_date.isoformat() if po.delivery_date else None,
            'total_amount': float(po.total_amount),
            'currency': {
                'id': po.currency.id,
                'code': po.currency.code,
                'symbol': po.currency.symbol
            },
            'status': po.status,
            'notes': po.notes,
            'project_id': po.project_id,
            'purchase_requisition_id': po.purchase_requisition_id,
            'quotation_id': po.quotation_id,
            'procurement_method': po.procurement_method,
            'created_at': po.created_at.isoformat()
        },
        'lines': lines_data
    })

@suppliers_bp.route('/purchase-orders/<int:po_id>/status', methods=['PUT'])
@check_permission('purchase_order_update')
def update_purchase_order_status(po_id):
    """Update purchase order status"""
    po = PurchaseOrder.query.get_or_404(po_id)
    data = request.get_json()
    
    if 'status' not in data:
        return jsonify({'message': 'Status is required'}), 400
    
    valid_statuses = ['pending', 'approved', 'ordered', 'partially_received', 'received', 'cancelled']
    if data['status'] not in valid_statuses:
        return jsonify({
            'message': 'Invalid status',
            'valid_statuses': valid_statuses
        }), 400
    
    old_status = po.status
    warnings = []
    if data['status'] == 'approved' and old_status != 'approved':
        try:
            posting.check_reviewer_id(po.created_by, g.current_user, 'approve', 'purchase order')
            rate = posting.rate_for(po.currency, po.order_date) or Decimal('1')
            approval_service.authorize('purchase_order', posting.money(po.total_amount * rate), g.current_user,
                                       'purchase_orders', po.id,
                                       org_unit_id=approval_service.document_unit([po.project_id]),
                                       preparer_id=po.created_by)
            warnings = budget_control.check_spending(
                [(l.budget_line_id, posting.money(l.total_amount * rate)) for l in po.lines], exclude_po_id=po.id)
        except PostingError as error:
            return jsonify({'message': error.message}), error.status
    po.status = data['status']
    
    try:
        db.session.commit()
        
        log_audit_trail('purchase_orders', po.id, 'UPDATE', 
                       old_values={'status': old_status}, 
                       new_values={'status': po.status})
        
        return jsonify({
            'id': po.id,
            'po_number': po.po_number,
            'status': po.status,
            'created_by': po.created_by,
            'budget_warnings': warnings,
            'message': 'Purchase order status updated successfully'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'message': 'Failed to update purchase order status',
            'request_id': internal_error_reference(e)
        }), 500

# ============================================================================
# SUPPLIER INVOICES MANAGEMENT
# ============================================================================

@suppliers_bp.route('/<int:supplier_id>/invoices', methods=['GET'])
@check_permission('supplier_read')
def get_supplier_invoices(supplier_id):
    """Get all invoices for a supplier"""
    supplier = Supplier.query.get_or_404(supplier_id)
    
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
        return datetime.strptime(value, '%Y-%m-%d').date()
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
    return jsonify(_serialize_invoice(SupplierInvoice.query.get_or_404(invoice_id)))


@suppliers_bp.route('/invoices/<int:invoice_id>/approve', methods=['POST'])
@check_permission('supplier_invoice_approve')
def approve_supplier_invoice(invoice_id):
    """Approve a draft invoice: Dr expense/asset lines, Cr accounts payable."""
    invoice = SupplierInvoice.query.get_or_404(invoice_id)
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
    invoice = SupplierInvoice.query.get_or_404(invoice_id)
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


# ============================================================================
# PAYMENTS MANAGEMENT
# ============================================================================

@suppliers_bp.route('/invoices/<int:invoice_id>/payments', methods=['POST'])
@check_permission('payment_create')
def record_payment(invoice_id):
    """Pay an approved invoice: Dr accounts payable, Cr bank (realized FX difference booked)."""
    invoice = SupplierInvoice.query.get_or_404(invoice_id)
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
    invoice = SupplierInvoice.query.get_or_404(invoice_id)
    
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

# ============================================================================
# ANALYTICS AND REPORTING
# ============================================================================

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
        'generated_at': datetime.utcnow().isoformat()
    })