# backend/api/suppliers/purchase_orders.py
"""Purchase orders of a supplier: create, read, status changes."""
from decimal import Decimal
from flask import g, jsonify, request
from models import Account, BudgetLine, Currency, Project, PurchaseOrder, PurchaseOrderLine, Supplier, db
from services import approval_service, budget_control, posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.numbering import next_number
from utils.query_params import parse_date
from .blueprint import suppliers_bp


@suppliers_bp.route('/<int:supplier_id>/purchase-orders', methods=['GET'])
@check_permission('supplier_read')
def get_supplier_purchase_orders(supplier_id):
    """Get all purchase orders for a supplier"""
    supplier = db.get_or_404(Supplier, supplier_id)
    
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
    supplier = db.session.get(Supplier, data['supplier_id'])
    if not supplier or not supplier.is_active:
        return jsonify({'message': 'Invalid or inactive supplier'}), 400
    
    # Validate date
    try:
        order_date = parse_date(data['order_date'])
    except ValueError:
        return jsonify({'message': 'Invalid order date format. Use YYYY-MM-DD'}), 400
    
    delivery_date = None
    if data.get('delivery_date'):
        try:
            delivery_date = parse_date(data['delivery_date'])
            if delivery_date <= order_date:
                return jsonify({'message': 'Delivery date must be after order date'}), 400
        except ValueError:
            return jsonify({'message': 'Invalid delivery date format. Use YYYY-MM-DD'}), 400
    
    # Validate lines
    if not data['lines'] or len(data['lines']) == 0:
        return jsonify({'message': 'Purchase order must have at least one line'}), 400
    
    # Validate currency (default: the base currency of the settings)
    currency = db.session.get(Currency, data['currency_id']) if data.get('currency_id') else posting.base_currency()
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
    po = db.get_or_404(PurchaseOrder, po_id)
    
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
    po = db.get_or_404(PurchaseOrder, po_id)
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
