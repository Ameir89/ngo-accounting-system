# backend/api/suppliers/directory.py
"""Suppliers: list, read, create, update, delete."""
from decimal import Decimal
from flask import jsonify, request
from models import PurchaseOrder, Supplier, SupplierInvoice, db
from services.audit_service import log_audit_trail
from sqlalchemy import func, or_
from utils.decorators import check_permission
from utils.error_handlers import internal_error_reference
from utils.numbering import next_number
from utils.query_params import parse_bool
from .blueprint import suppliers_bp, validator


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
    supplier = db.get_or_404(Supplier, supplier_id)
    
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
    supplier = db.get_or_404(Supplier, supplier_id)
    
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
