# backend/services/approval_service.py
"""Approval matrix and delegation (G25).

authorize(document_type, amount, user, ...) runs where a document is
approved, after the permission check and segregation of duties:

* No active rule for the document type: nothing more is required (the
  permission decides, as before).
* Otherwise the rules whose amount band holds the amount (base currency,
  min inclusive, max exclusive) are taken from the most specific unit: the
  document's unit, then its parent units, then rules without a unit.
  No such rule: the approval is refused (the amount is outside the matrix).
* The user must be a rule's named approver or hold its role, or act for
  such a person under an active delegation covering the document type and
  today. A delegation never lets someone approve a document prepared by the
  person they act for.

Each authorization through the matrix is written to the audit log with the
rule and, for a delegated approval, the person acted for.
"""
from datetime import date

from models import db, ApprovalRule, Delegation, Project, User
from services import scope_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError, money

DOCUMENT_TYPES = ('journal_entry', 'supplier_invoice', 'purchase_order', 'purchase_requisition', 'voucher',
                  'advance', 'budget')


def document_unit(project_ids=(), explicit=None):
    """The unit of a document: explicit, or the one unit shared by its projects."""
    if explicit:
        return explicit
    ids = {p for p in project_ids if p}
    if not ids:
        return None
    units = {u for (u,) in db.session.query(Project.org_unit_id).filter(Project.id.in_(ids)).all()}
    return units.pop() if len(units) == 1 else None


def _in_band(rule, amount):
    if amount < money(rule.min_amount):
        return False
    return rule.max_amount is None or amount < money(rule.max_amount)


def applicable_rules(document_type, amount, org_unit_id=None):
    """(has_rules, rules) for the most specific unit level holding the amount."""
    rules = ApprovalRule.query.filter_by(document_type=document_type, is_active=True).all()
    if not rules:
        return False, []
    amount = money(amount)
    levels = scope_service.unit_ancestors(org_unit_id) + [None]
    for unit in levels:
        matching = [r for r in rules if r.org_unit_id == unit and _in_band(r, amount)]
        if matching:
            return True, matching
    return True, []


def _qualifies(person, rules):
    for rule in rules:
        if rule.approver_user_id is not None and rule.approver_user_id == person.id:
            return rule
        if rule.approver_role_id is not None and rule.approver_role_id == person.role_id:
            return rule
    return None


def active_delegations(user, document_type=None, on_date=None):
    on_date = on_date or date.today()
    rows = Delegation.query.filter(
        Delegation.delegate_id == user.id, Delegation.is_active.is_(True),
        Delegation.start_date <= on_date, Delegation.end_date >= on_date,
    ).all()
    if document_type is None:
        return rows
    return [d for d in rows if not d.document_types or
            document_type in [t.strip() for t in d.document_types.split(',')]]


def describe(rules):
    names = []
    for rule in rules:
        if rule.approver_user is not None:
            names.append(rule.approver_user.username)
        if rule.approver_role is not None:
            names.append(rule.approver_role.name)
    return ', '.join(sorted(set(names))) or 'nobody'


def authorize(document_type, amount, user, table=None, record_id=None, org_unit_id=None, preparer_id=None):
    """Return None (no matrix) or {'rule_id', 'on_behalf_of'}; raise PostingError(403)."""
    has_rules, rules = applicable_rules(document_type, amount, org_unit_id)
    if not has_rules:
        return None
    amount = money(amount)
    if not rules:
        raise PostingError(f'No approval rule covers a {document_type.replace("_", " ")} of {amount}; '
                           'ask an administrator to extend the approval matrix', 403)
    rule = _qualifies(user, rules)
    on_behalf_of = None
    if rule is None:
        for delegation in active_delegations(user, document_type):
            if preparer_id is not None and delegation.delegator_id == preparer_id:
                continue
            delegator = db.session.get(User, delegation.delegator_id)
            if delegator is None or not delegator.is_active:
                continue
            rule = _qualifies(delegator, rules)
            if rule is not None:
                on_behalf_of = delegator.id
                break
    if rule is None:
        raise PostingError(f'Approving a {document_type.replace("_", " ")} of {amount} requires: {describe(rules)}',
                           403)
    if table and record_id:
        log_audit_trail(table, record_id, 'AUTHORIZE', new_values={
            'document_type': document_type, 'amount': str(amount), 'rule_id': rule.id,
            'on_behalf_of': on_behalf_of}, user_id=user.id, commit=False)
    return {'rule_id': rule.id, 'on_behalf_of': on_behalf_of}


def authority_of(user):
    """What the user may approve: own rules and delegated ones."""
    own = []
    delegated = []
    for rule in ApprovalRule.query.filter_by(is_active=True).order_by(ApprovalRule.document_type,
                                                                      ApprovalRule.min_amount).all():
        if _qualifies(user, [rule]):
            own.append(serialize_rule(rule))
    for delegation in active_delegations(user):
        delegator = db.session.get(User, delegation.delegator_id)
        types = [t.strip() for t in delegation.document_types.split(',')] if delegation.document_types else None
        for rule in ApprovalRule.query.filter_by(is_active=True).all():
            if _qualifies(delegator, [rule]) and (types is None or rule.document_type in types):
                delegated.append({**serialize_rule(rule), 'on_behalf_of': delegator.username,
                                  'until': delegation.end_date.isoformat()})
    return {'own': own, 'delegated': delegated}


def serialize_rule(rule):
    return {'id': rule.id, 'document_type': rule.document_type, 'org_unit_id': rule.org_unit_id,
            'org_unit': rule.org_unit.code if rule.org_unit else None,
            'min_amount': float(rule.min_amount),
            'max_amount': float(rule.max_amount) if rule.max_amount is not None else None,
            'approver_role_id': rule.approver_role_id,
            'approver_role': rule.approver_role.name if rule.approver_role else None,
            'approver_user_id': rule.approver_user_id,
            'approver_user': rule.approver_user.username if rule.approver_user else None,
            'description': rule.description, 'is_active': rule.is_active}


def serialize_delegation(d):
    return {'id': d.id, 'delegator_id': d.delegator_id, 'delegator': d.delegator.username if d.delegator else None,
            'delegate_id': d.delegate_id, 'delegate': d.delegate.username if d.delegate else None,
            'start_date': d.start_date.isoformat(), 'end_date': d.end_date.isoformat(),
            'document_types': [t.strip() for t in d.document_types.split(',')] if d.document_types else None,
            'reason': d.reason, 'is_active': d.is_active,
            'revoked_at': d.revoked_at.isoformat() if d.revoked_at else None,
            'current': d.is_active and d.start_date <= date.today() <= d.end_date}
