# backend/services/scope_service.py
"""Data scope by organizational unit (G25).

A user's data_scope is 'all' (default) or 'unit'. A 'unit' user sees only
projects of their unit and the units below it, and the records that hang off
those projects: grants, budgets, activities, purchase requisitions and
orders, and journal entries with a line on one of those projects (plus the
entries the user prepared). Records with no project (organization-wide
budgets, grants without a project) and the organization-wide statements are
outside a unit scope.

Requests outside the scope get 404 for a single record (the record is not
revealed) and are left out of lists.
"""
from flask import abort, g, has_request_context, jsonify

from models import db, Budget, JournalEntry, JournalEntryLine, OrgUnit, Project


def current_user():
    return getattr(g, 'current_user', None) if has_request_context() else None


def unit_subtree(unit_id):
    """The unit and every unit below it."""
    if unit_id is None:
        return set()
    children = {}
    for child_id, parent_id in db.session.query(OrgUnit.id, OrgUnit.parent_id).all():
        children.setdefault(parent_id, []).append(child_id)
    result, stack = set(), [unit_id]
    while stack:
        current = stack.pop()
        if current in result:
            continue
        result.add(current)
        stack.extend(children.get(current, []))
    return result


def unit_ancestors(unit_id):
    """[unit, parent, grandparent, ...]"""
    chain, seen = [], set()
    while unit_id is not None and unit_id not in seen:
        seen.add(unit_id)
        chain.append(unit_id)
        unit = db.session.get(OrgUnit, unit_id)
        unit_id = unit.parent_id if unit else None
    return chain


def is_limited(user=None):
    user = user or current_user()
    return user is not None and (user.data_scope or 'all') == 'unit'


def visible_unit_ids(user=None):
    """None = everything; otherwise the set of unit ids the user may see."""
    user = user or current_user()
    if not is_limited(user):
        return None
    return unit_subtree(user.org_unit_id)


def visible_project_ids(user=None):
    units = visible_unit_ids(user)
    if units is None:
        return None
    if not units:
        return set()
    return {pid for (pid,) in db.session.query(Project.id).filter(Project.org_unit_id.in_(units)).all()}


def project_visible(project_id, user=None):
    ids = visible_project_ids(user)
    return ids is None or (project_id is not None and project_id in ids)


def require_project_visible(project, user=None):
    if project is not None and not project_visible(project.id, user):
        abort(404)
    return project


def require_grant_visible(grant, user=None):
    if grant is not None and not project_visible(grant.project_id, user):
        abort(404)
    return grant


def require_budget_visible(budget, user=None):
    if budget is not None and not project_visible(budget.project_id, user):
        abort(404)
    return budget


def require_unit_visible(org_unit_id, project_id=None, user=None):
    """For documents that carry a unit and/or a project (requisitions)."""
    units = visible_unit_ids(user)
    if units is None:
        return True
    if org_unit_id is not None and org_unit_id in units:
        return True
    if project_id is not None and project_visible(project_id, user):
        return True
    abort(404)


def entry_visible(entry, user=None):
    user = user or current_user()
    ids = visible_project_ids(user)
    if ids is None or entry.created_by == user.id:
        return True
    return any(line.project_id in ids for line in entry.lines)


def filter_projects(query, user=None):
    ids = visible_project_ids(user)
    return query if ids is None else query.filter(Project.id.in_(list(ids) or [-1]))


def filter_by_project_column(query, column, user=None):
    ids = visible_project_ids(user)
    return query if ids is None else query.filter(column.in_(list(ids) or [-1]))


def filter_journal_entries(query, user=None):
    user = user or current_user()
    ids = visible_project_ids(user)
    if ids is None:
        return query
    on_projects = db.session.query(JournalEntryLine.journal_entry_id).filter(
        JournalEntryLine.project_id.in_(list(ids) or [-1]))
    return query.filter(db.or_(JournalEntry.id.in_(on_projects), JournalEntry.created_by == user.id))


def full_scope_required():
    """Response for organization-wide data asked by a unit-scoped user, else None."""
    if is_limited():
        return jsonify({'message': 'Organization-wide reports need an organization-wide data scope'}), 403
    return None


def organization_wide(view):
    """Decorator (under @check_permission) for organization-wide reports."""
    from functools import wraps

    @wraps(view)
    def wrapper(*args, **kwargs):
        refused = full_scope_required()
        if refused is not None:
            return refused
        return view(*args, **kwargs)
    return wrapper


def document_visible(entity_type, record, user=None):
    """Whether a unit-scoped user may see a document and its attachments.

    A document is visible when the user prepared it or when it is tied to a
    visible project (its own project, or a project on one of its lines).
    Documents with no project (for example bank statements) are
    organization-wide, so outside a unit scope.
    """
    user = user or current_user()
    ids = visible_project_ids(user)
    if ids is None:
        return True
    if record is None:
        return False
    if entity_type == 'journal_entry':
        return entry_visible(record, user)
    owner = getattr(record, 'created_by', None) or getattr(record, 'imported_by', None)
    if owner is not None and owner == user.id:
        return True
    projects = set()
    if getattr(record, 'project_id', None) is not None:
        projects.add(record.project_id)
    for line in getattr(record, 'lines', None) or []:
        if getattr(line, 'project_id', None) is not None:
            projects.add(line.project_id)
    return bool(projects & ids)
