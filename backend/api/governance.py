# backend/api/governance.py
"""Organization structure and governance endpoints (G25), under /api/v1/governance.

Units        GET/POST /org-units, PUT /org-units/<id>
User scope   PUT /users/<id>/scope  (org_unit_id, data_scope)
Projects     PUT /projects/<id>/org-unit
Matrix       GET/POST /approval-rules, PUT/DELETE /approval-rules/<id>
Delegation   GET/POST /delegations, POST /delegations/<id>/revoke
Me           GET /my-authority
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from models import db, ApprovalRule, Delegation, OrgUnit, Project, Role, User
from services import approval_service, scope_service
from services.audit_service import log_audit_trail
from utils.decorators import check_permission
from utils.permissions import missing_for, user_permission_set
from utils.query_params import parse_bool

governance_bp = Blueprint('governance', __name__)

UNIT_TYPES = ('branch', 'office', 'department')


class BadRequest(ValueError):
    pass


def _bad(error, status=400):
    db.session.rollback()
    return jsonify({'message': str(error)}), status


def _id(value, field):
    if value in (None, ''):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise BadRequest(f'{field} must be an id')


def _date(value, field):
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise BadRequest(f'{field} is required (YYYY-MM-DD)')


def _amount(value, field, required=True):
    if value in (None, ''):
        if required:
            raise BadRequest(f'{field} is required')
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BadRequest(f'{field} must be a number')
    if amount < 0:
        raise BadRequest(f'{field} cannot be negative')
    return amount


def _has_permission(user, permission):
    import json
    try:
        permissions = json.loads(user.role.permissions or '[]')
    except (TypeError, ValueError):
        return False
    return '*' in permissions or permission in permissions


# --------------------------------------------------------------------------- units
def _serialize_unit(unit):
    return {'id': unit.id, 'code': unit.code, 'name': unit.name, 'name_ar': unit.name_ar,
            'unit_type': unit.unit_type, 'parent_id': unit.parent_id, 'head_user_id': unit.head_user_id,
            'is_active': unit.is_active,
            'user_count': User.query.filter_by(org_unit_id=unit.id).count(),
            'project_count': Project.query.filter_by(org_unit_id=unit.id).count()}


def _apply_unit(unit, data):
    if 'code' in data or unit.code is None:
        code = str(data.get('code') or '').strip()
        if not code:
            raise BadRequest('code is required')
        clash = OrgUnit.query.filter_by(code=code).first()
        if clash is not None and clash is not unit:
            raise BadRequest(f'Unit {code} already exists')
        unit.code = code[:20]
    if 'name' in data or unit.name is None:
        name = str(data.get('name') or '').strip()
        if not name:
            raise BadRequest('name is required')
        unit.name = name[:100]
    if 'name_ar' in data:
        unit.name_ar = (data['name_ar'] or '')[:100] or None
    if 'unit_type' in data:
        if data['unit_type'] not in UNIT_TYPES:
            raise BadRequest(f'unit_type must be one of {", ".join(UNIT_TYPES)}')
        unit.unit_type = data['unit_type']
    if 'parent_id' in data:
        parent_id = _id(data['parent_id'], 'parent_id')
        if parent_id is not None:
            if db.session.get(OrgUnit, parent_id) is None:
                raise BadRequest('parent unit not found')
            if unit.id is not None and parent_id in scope_service.unit_subtree(unit.id):
                raise BadRequest('A unit cannot be placed under itself or one of its sub-units')
        unit.parent_id = parent_id
    if 'head_user_id' in data:
        head_id = _id(data['head_user_id'], 'head_user_id')
        if head_id is not None and db.session.get(User, head_id) is None:
            raise BadRequest('head user not found')
        unit.head_user_id = head_id
    if 'is_active' in data:
        unit.is_active = parse_bool(data['is_active'])


@governance_bp.route('/org-units', methods=['GET'])
@check_permission('org_unit_read')
def list_units():
    units = OrgUnit.query.order_by(OrgUnit.code).all()
    nodes = {u.id: {**_serialize_unit(u), 'children': []} for u in units}
    roots = []
    for unit in units:
        (nodes[unit.parent_id]['children'] if unit.parent_id in nodes else roots).append(nodes[unit.id])
    return jsonify({'org_units': [_serialize_unit(u) for u in units], 'tree': roots})


@governance_bp.route('/org-units', methods=['POST'])
@check_permission('org_unit_manage')
def create_unit():
    unit = OrgUnit(unit_type='department')
    try:
        _apply_unit(unit, request.get_json(silent=True) or {})
    except BadRequest as error:
        return _bad(error)
    db.session.add(unit)
    db.session.flush()
    log_audit_trail('org_units', unit.id, 'INSERT', new_values={'code': unit.code, 'parent_id': unit.parent_id},
                    commit=False)
    db.session.commit()
    return jsonify(_serialize_unit(unit)), 201


@governance_bp.route('/org-units/<int:unit_id>', methods=['PUT'])
@check_permission('org_unit_manage')
def update_unit(unit_id):
    unit = db.session.get(OrgUnit, unit_id)
    if unit is None:
        return jsonify({'message': 'Unit not found'}), 404
    old = {'code': unit.code, 'parent_id': unit.parent_id, 'is_active': unit.is_active}
    try:
        _apply_unit(unit, request.get_json(silent=True) or {})
    except BadRequest as error:
        return _bad(error)
    log_audit_trail('org_units', unit.id, 'UPDATE', old_values=old,
                    new_values={'code': unit.code, 'parent_id': unit.parent_id, 'is_active': unit.is_active},
                    commit=False)
    db.session.commit()
    return jsonify(_serialize_unit(unit))


@governance_bp.route('/users/<int:user_id>/scope', methods=['PUT'])
@check_permission('org_unit_manage')
@scope_service.organization_wide
def set_user_scope(user_id):
    """Only organization-wide users set scopes (a unit-scoped user could
    otherwise widen their own), and only for accounts holding no more
    permissions than they do."""
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({'message': 'User not found'}), 404
    if user.id != g.current_user.id:
        missing = missing_for(user_permission_set(g.current_user), user_permission_set(user))
        if missing:
            return jsonify({'message': 'You cannot change the scope of an account with permissions you do not hold',
                            'code': 'privilege_escalation'}), 403
    data = request.get_json(silent=True) or {}
    old = {'org_unit_id': user.org_unit_id, 'data_scope': user.data_scope}
    try:
        if 'org_unit_id' in data:
            unit_id = _id(data['org_unit_id'], 'org_unit_id')
            if unit_id is not None and db.session.get(OrgUnit, unit_id) is None:
                raise BadRequest('unit not found')
            user.org_unit_id = unit_id
        if 'data_scope' in data:
            if data['data_scope'] not in ('all', 'unit'):
                raise BadRequest("data_scope must be 'all' or 'unit'")
            user.data_scope = data['data_scope']
        if user.data_scope == 'unit' and user.org_unit_id is None:
            raise BadRequest('A unit data scope needs an org unit')
    except BadRequest as error:
        return _bad(error)
    log_audit_trail('users', user.id, 'SCOPE', old_values=old,
                    new_values={'org_unit_id': user.org_unit_id, 'data_scope': user.data_scope}, commit=False)
    db.session.commit()
    return jsonify({'id': user.id, 'username': user.username, 'org_unit_id': user.org_unit_id,
                    'data_scope': user.data_scope})


@governance_bp.route('/projects/<int:project_id>/org-unit', methods=['PUT'])
@check_permission('org_unit_manage')
def set_project_unit(project_id):
    project = db.session.get(Project, project_id)
    if project is None:
        return jsonify({'message': 'Project not found'}), 404
    try:
        unit_id = _id((request.get_json(silent=True) or {}).get('org_unit_id'), 'org_unit_id')
        if unit_id is not None and db.session.get(OrgUnit, unit_id) is None:
            raise BadRequest('unit not found')
    except BadRequest as error:
        return _bad(error)
    old = project.org_unit_id
    project.org_unit_id = unit_id
    log_audit_trail('projects', project.id, 'UPDATE', old_values={'org_unit_id': old},
                    new_values={'org_unit_id': unit_id}, commit=False)
    db.session.commit()
    return jsonify({'id': project.id, 'org_unit_id': project.org_unit_id})


# --------------------------------------------------------------------------- approval matrix
def _apply_rule(rule, data):
    if 'document_type' in data or rule.document_type is None:
        if data.get('document_type') not in approval_service.DOCUMENT_TYPES:
            raise BadRequest(f'document_type must be one of {", ".join(approval_service.DOCUMENT_TYPES)}')
        rule.document_type = data['document_type']
    if 'org_unit_id' in data:
        unit_id = _id(data['org_unit_id'], 'org_unit_id')
        if unit_id is not None and db.session.get(OrgUnit, unit_id) is None:
            raise BadRequest('unit not found')
        rule.org_unit_id = unit_id
    if 'min_amount' in data or rule.min_amount is None:
        rule.min_amount = _amount(data.get('min_amount', 0), 'min_amount')
    if 'max_amount' in data:
        rule.max_amount = _amount(data['max_amount'], 'max_amount', required=False)
    if rule.max_amount is not None and rule.max_amount <= rule.min_amount:
        raise BadRequest('max_amount must be above min_amount')
    if 'approver_role_id' in data:
        role_id = _id(data['approver_role_id'], 'approver_role_id')
        if role_id is not None and db.session.get(Role, role_id) is None:
            raise BadRequest('role not found')
        rule.approver_role_id = role_id
    if 'approver_user_id' in data:
        user_id = _id(data['approver_user_id'], 'approver_user_id')
        if user_id is not None and db.session.get(User, user_id) is None:
            raise BadRequest('user not found')
        rule.approver_user_id = user_id
    if rule.approver_role_id is None and rule.approver_user_id is None:
        raise BadRequest('Give approver_role_id or approver_user_id')
    if 'description' in data:
        rule.description = (data['description'] or '')[:200] or None
    if 'is_active' in data:
        rule.is_active = parse_bool(data['is_active'])


@governance_bp.route('/approval-rules', methods=['GET'])
@check_permission('approval_rule_read')
def list_rules():
    query = ApprovalRule.query
    if request.args.get('document_type'):
        query = query.filter_by(document_type=request.args['document_type'])
    rules = query.order_by(ApprovalRule.document_type, ApprovalRule.org_unit_id, ApprovalRule.min_amount).all()
    return jsonify({'rules': [approval_service.serialize_rule(r) for r in rules],
                    'document_types': list(approval_service.DOCUMENT_TYPES)})


@governance_bp.route('/approval-rules', methods=['POST'])
@check_permission('approval_rule_manage')
def create_rule():
    rule = ApprovalRule()
    try:
        _apply_rule(rule, request.get_json(silent=True) or {})
    except BadRequest as error:
        return _bad(error)
    db.session.add(rule)
    db.session.flush()
    log_audit_trail('approval_rules', rule.id, 'INSERT', new_values=approval_service.serialize_rule(rule),
                    commit=False)
    db.session.commit()
    return jsonify(approval_service.serialize_rule(rule)), 201


@governance_bp.route('/approval-rules/<int:rule_id>', methods=['PUT'])
@check_permission('approval_rule_manage')
def update_rule(rule_id):
    rule = db.session.get(ApprovalRule, rule_id)
    if rule is None:
        return jsonify({'message': 'Rule not found'}), 404
    old = approval_service.serialize_rule(rule)
    try:
        _apply_rule(rule, request.get_json(silent=True) or {})
    except BadRequest as error:
        return _bad(error)
    log_audit_trail('approval_rules', rule.id, 'UPDATE', old_values=old,
                    new_values=approval_service.serialize_rule(rule), commit=False)
    db.session.commit()
    return jsonify(approval_service.serialize_rule(rule))


@governance_bp.route('/approval-rules/<int:rule_id>', methods=['DELETE'])
@check_permission('approval_rule_manage')
def deactivate_rule(rule_id):
    rule = db.session.get(ApprovalRule, rule_id)
    if rule is None:
        return jsonify({'message': 'Rule not found'}), 404
    rule.is_active = False
    log_audit_trail('approval_rules', rule.id, 'DEACTIVATE', new_values={'is_active': False}, commit=False)
    db.session.commit()
    return jsonify(approval_service.serialize_rule(rule))


# --------------------------------------------------------------------------- delegation
@governance_bp.route('/delegations', methods=['GET'])
@check_permission('delegation_manage')
def list_delegations():
    user = g.current_user
    query = Delegation.query
    if not _has_permission(user, 'approval_rule_manage'):
        query = query.filter(db.or_(Delegation.delegator_id == user.id, Delegation.delegate_id == user.id))
    items = query.order_by(Delegation.start_date.desc()).all()
    return jsonify({'delegations': [approval_service.serialize_delegation(d) for d in items]})


@governance_bp.route('/delegations', methods=['POST'])
@check_permission('delegation_manage')
def create_delegation():
    """Delegate your own approval authority (administrators may name the delegator)."""
    data = request.get_json(silent=True) or {}
    user = g.current_user
    try:
        delegator_id = _id(data.get('delegator_id'), 'delegator_id') or user.id
        if delegator_id != user.id and not _has_permission(user, 'approval_rule_manage'):
            return jsonify({'message': 'You can only delegate your own authority'}), 403
        delegate_id = _id(data.get('delegate_id'), 'delegate_id')
        delegate = db.session.get(User, delegate_id) if delegate_id else None
        if delegate is None or not delegate.is_active:
            raise BadRequest('delegate_id must be an active user')
        if delegate_id == delegator_id:
            raise BadRequest('A user cannot delegate to themselves')
        start, end = _date(data.get('start_date'), 'start_date'), _date(data.get('end_date'), 'end_date')
        if end < start:
            raise BadRequest('end_date cannot be before start_date')
        if (end - start).days > 366:
            raise BadRequest('A delegation can last at most a year')
        types = data.get('document_types')
        if types:
            if not isinstance(types, list) or any(t not in approval_service.DOCUMENT_TYPES for t in types):
                raise BadRequest(f'document_types must be a list of {", ".join(approval_service.DOCUMENT_TYPES)}')
            types = ','.join(types)
        else:
            types = None
    except BadRequest as error:
        return _bad(error)
    delegation = Delegation(delegator_id=delegator_id, delegate_id=delegate_id, start_date=start, end_date=end,
                            document_types=types, reason=(data.get('reason') or '')[:300] or None,
                            created_by=user.id)
    db.session.add(delegation)
    db.session.flush()
    log_audit_trail('delegations', delegation.id, 'INSERT',
                    new_values=approval_service.serialize_delegation(delegation), commit=False)
    db.session.commit()
    return jsonify(approval_service.serialize_delegation(delegation)), 201


@governance_bp.route('/delegations/<int:delegation_id>/revoke', methods=['POST'])
@check_permission('delegation_manage')
def revoke_delegation(delegation_id):
    delegation = db.session.get(Delegation, delegation_id)
    if delegation is None:
        return jsonify({'message': 'Delegation not found'}), 404
    user = g.current_user
    if delegation.delegator_id != user.id and not _has_permission(user, 'approval_rule_manage'):
        return jsonify({'message': 'Only the delegator or an administrator can revoke a delegation'}), 403
    if not delegation.is_active:
        return jsonify({'message': 'The delegation is already revoked'}), 409
    delegation.is_active = False
    delegation.revoked_at = datetime.utcnow()
    log_audit_trail('delegations', delegation.id, 'REVOKE', new_values={'is_active': False}, commit=False)
    db.session.commit()
    return jsonify(approval_service.serialize_delegation(delegation))


@governance_bp.route('/my-authority', methods=['GET'])
@check_permission('dashboard_read')
def my_authority():
    user = g.current_user
    return jsonify({'user_id': user.id, 'org_unit_id': user.org_unit_id, 'data_scope': user.data_scope,
                    **approval_service.authority_of(user)})
