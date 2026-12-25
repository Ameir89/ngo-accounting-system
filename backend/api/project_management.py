# backend/api/project_management.py
"""Project management and MEL endpoints (G23), under /api/v1/projects.

Lifecycle    PUT /<id>/lifecycle, GET /<id>/closure-check, POST /<id>/close, POST /<id>/reopen
Milestones   GET/POST /<id>/milestones, PUT/DELETE /milestones/<mid>
Logframe     GET/POST /<id>/logframe, PUT/DELETE /logframe/<lid>
Indicators   GET/POST /<id>/indicators, PUT /indicators/<iid>,
             POST /indicators/<iid>/measurements, DELETE /measurements/<mid>
Reports      GET /<id>/progress, GET /<id>/funding, GET /<id>/final-report

Activities (work plan) stay in api/projects.py.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from models import (db, Indicator, IndicatorMeasurement, LogframeItem, Project, ProjectActivity,
                    ProjectMilestone)
from services import project_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from services.scope_service import require_project_visible
from utils.decorators import check_permission
from utils.query_params import parse_bool

project_management_bp = Blueprint('project_management', __name__)

LOGFRAME_LEVELS = ('goal', 'outcome', 'output', 'activity')
PARENT_LEVEL = {'outcome': 'goal', 'output': 'outcome', 'activity': 'output'}


class BadRequest(ValueError):
    pass


def _error(error):
    if isinstance(error, PostingError):
        return jsonify({'message': error.message}), error.status
    return jsonify({'message': str(error)}), 400


def _date(value, field, required=False):
    if value in (None, ''):
        if required:
            raise BadRequest(f'{field} is required (YYYY-MM-DD)')
        return None
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').date()
    except ValueError:
        raise BadRequest(f'{field} must use YYYY-MM-DD')


def _decimal(value, field, required=False):
    if value in (None, ''):
        if required:
            raise BadRequest(f'{field} is required')
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BadRequest(f'{field} must be a number')


def _project(project_id):
    project = db.session.get(Project, project_id)
    if project is not None:
        require_project_visible(project)
    return project


def _not_found(what='Project'):
    return jsonify({'message': f'{what} not found'}), 404


def _editable(project):
    if project.status == 'closed':
        raise PostingError(f'Project {project.code} is closed', 409)


def _activity_of(project, activity_id):
    if activity_id in (None, ''):
        return None
    activity = db.session.get(ProjectActivity, int(activity_id))
    if activity is None or activity.project_id != project.id:
        raise BadRequest('activity_id must be an activity of this project')
    return activity.id


# --------------------------------------------------------------------------- lifecycle
@project_management_bp.route('/<int:project_id>/lifecycle', methods=['PUT'])
@check_permission('project_update')
def set_lifecycle(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    status = (request.get_json(silent=True) or {}).get('status')
    if status not in ('planning', 'active', 'on_hold'):
        return jsonify({'message': "status must be planning, active or on_hold; close a project with /close"}), 400
    if project.status == 'closed':
        return jsonify({'message': 'Reopen a closed project with /reopen'}), 409
    old = project.status
    project.status = status
    log_audit_trail('projects', project.id, 'STATUS', old_values={'status': old}, new_values={'status': status},
                    commit=False)
    db.session.commit()
    return jsonify({'id': project.id, 'status': project.status})


@project_management_bp.route('/<int:project_id>/closure-check', methods=['GET'])
@check_permission('project_read')
def closure_check(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    blockers = project_service.closure_blockers(project) if project.status != 'closed' else []
    return jsonify({'project_id': project.id, 'status': project.status, 'can_close': not blockers and
                    project.status != 'closed', 'blockers': blockers})


@project_management_bp.route('/<int:project_id>/close', methods=['POST'])
@check_permission('project_close')
def close_project(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    try:
        project_service.close(project, g.current_user, notes=data.get('notes'))
    except PostingError as error:
        db.session.rollback()
        return _error(error)
    db.session.commit()
    return jsonify({'id': project.id, 'status': project.status, 'message': f'Project {project.code} closed'})


@project_management_bp.route('/<int:project_id>/reopen', methods=['POST'])
@check_permission('project_close')
def reopen_project(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    reason = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    try:
        project_service.reopen(project, g.current_user, reason)
    except PostingError as error:
        return _error(error)
    db.session.commit()
    return jsonify({'id': project.id, 'status': project.status, 'message': f'Project {project.code} reopened'})


# --------------------------------------------------------------------------- milestones
def _apply_milestone(project, milestone, data):
    if 'name' in data or milestone.name is None:
        name = str(data.get('name') or '').strip()
        if not name:
            raise BadRequest('name is required')
        milestone.name = name[:200]
    if 'due_date' in data or milestone.due_date is None:
        milestone.due_date = _date(data.get('due_date'), 'due_date', required=True)
    if 'activity_id' in data:
        milestone.activity_id = _activity_of(project, data['activity_id'])
    if 'status' in data:
        if data['status'] not in ('pending', 'achieved', 'cancelled'):
            raise BadRequest('status must be pending, achieved or cancelled')
        milestone.status = data['status']
        if milestone.status == 'achieved':
            milestone.achieved_date = _date(data.get('achieved_date'), 'achieved_date') or date.today()
        else:
            milestone.achieved_date = None
    if 'notes' in data:
        milestone.notes = data['notes'] or None


@project_management_bp.route('/<int:project_id>/milestones', methods=['GET'])
@check_permission('project_read')
def list_milestones(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    items = ProjectMilestone.query.filter_by(project_id=project.id).order_by(ProjectMilestone.due_date).all()
    return jsonify({'milestones': [project_service.serialize_milestone(m) for m in items]})


@project_management_bp.route('/<int:project_id>/milestones', methods=['POST'])
@check_permission('project_update')
def create_milestone(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    milestone = ProjectMilestone(project_id=project.id)
    try:
        _editable(project)
        _apply_milestone(project, milestone, request.get_json(silent=True) or {})
    except (BadRequest, PostingError) as error:
        return _error(error)
    db.session.add(milestone)
    db.session.flush()
    log_audit_trail('project_milestones', milestone.id, 'INSERT',
                    new_values=project_service.serialize_milestone(milestone), commit=False)
    db.session.commit()
    return jsonify(project_service.serialize_milestone(milestone)), 201


@project_management_bp.route('/milestones/<int:milestone_id>', methods=['PUT'])
@check_permission('project_update')
def update_milestone(milestone_id):
    milestone = db.session.get(ProjectMilestone, milestone_id)
    project = _project(milestone.project_id) if milestone else None
    if project is None:
        return _not_found('Milestone')
    old = project_service.serialize_milestone(milestone)
    try:
        _editable(project)
        _apply_milestone(project, milestone, request.get_json(silent=True) or {})
    except (BadRequest, PostingError) as error:
        db.session.rollback()
        return _error(error)
    log_audit_trail('project_milestones', milestone.id, 'UPDATE', old_values=old,
                    new_values=project_service.serialize_milestone(milestone), commit=False)
    db.session.commit()
    return jsonify(project_service.serialize_milestone(milestone))


@project_management_bp.route('/milestones/<int:milestone_id>', methods=['DELETE'])
@check_permission('project_update')
def delete_milestone(milestone_id):
    milestone = db.session.get(ProjectMilestone, milestone_id)
    project = _project(milestone.project_id) if milestone else None
    if project is None:
        return _not_found('Milestone')
    try:
        _editable(project)
    except PostingError as error:
        return _error(error)
    log_audit_trail('project_milestones', milestone.id, 'DELETE',
                    old_values=project_service.serialize_milestone(milestone), commit=False)
    db.session.delete(milestone)
    db.session.commit()
    return jsonify({'message': 'Milestone deleted'})


# --------------------------------------------------------------------------- logframe
def _serialize_logframe(item):
    return {'id': item.id, 'project_id': item.project_id, 'parent_id': item.parent_id, 'level': item.level,
            'code': item.code, 'statement': item.statement, 'assumptions': item.assumptions,
            'activity_id': item.activity_id, 'sort_order': item.sort_order}


def _apply_logframe(project, item, data):
    if 'level' in data or item.level is None:
        if data.get('level') not in LOGFRAME_LEVELS:
            raise BadRequest(f'level must be one of {", ".join(LOGFRAME_LEVELS)}')
        item.level = data['level']
    if 'code' in data or item.code is None:
        code = str(data.get('code') or '').strip()
        if not code:
            raise BadRequest('code is required')
        item.code = code[:20]
    if 'statement' in data or item.statement is None:
        statement = str(data.get('statement') or '').strip()
        if not statement:
            raise BadRequest('statement is required')
        item.statement = statement
    if 'parent_id' in data:
        item.parent_id = int(data['parent_id']) if data['parent_id'] not in (None, '') else None
    expected_parent = PARENT_LEVEL.get(item.level)
    if item.parent_id is not None:
        parent = db.session.get(LogframeItem, item.parent_id)
        if parent is None or parent.project_id != project.id:
            raise BadRequest('parent_id must be a logframe item of this project')
        if parent.level != expected_parent:
            raise BadRequest(f'The parent of a {item.level} must be a {expected_parent}')
    elif item.level != 'goal' and 'parent_id' in data:
        raise BadRequest(f'A {item.level} needs a parent {expected_parent}')
    if item.level == 'goal':
        item.parent_id = None
    if 'activity_id' in data:
        item.activity_id = _activity_of(project, data['activity_id'])
    if item.activity_id and item.level != 'activity':
        raise BadRequest('Only activity rows link to a work plan activity')
    for field in ('assumptions',):
        if field in data:
            setattr(item, field, data[field] or None)
    if 'sort_order' in data:
        item.sort_order = int(data['sort_order'] or 0)


@project_management_bp.route('/<int:project_id>/logframe', methods=['GET'])
@check_permission('project_read')
def get_logframe(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    items = LogframeItem.query.filter_by(project_id=project.id).order_by(LogframeItem.sort_order,
                                                                         LogframeItem.code).all()
    indicators = Indicator.query.filter_by(project_id=project.id).all()
    by_item = {}
    for indicator in indicators:
        by_item.setdefault(indicator.logframe_item_id, []).append(project_service.indicator_status(indicator))
    nodes = {i.id: {**_serialize_logframe(i), 'indicators': by_item.get(i.id, []), 'children': []} for i in items}
    roots = []
    for item in items:
        node = nodes[item.id]
        (nodes[item.parent_id]['children'] if item.parent_id in nodes else roots).append(node)
    return jsonify({'project_id': project.id, 'tree': roots, 'items': [_serialize_logframe(i) for i in items],
                    'unlinked_indicators': by_item.get(None, [])})


@project_management_bp.route('/<int:project_id>/logframe', methods=['POST'])
@check_permission('project_update')
def create_logframe_item(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    item = LogframeItem(project_id=project.id)
    try:
        _editable(project)
        if data.get('level') not in (None, 'goal') and not data.get('parent_id'):
            raise BadRequest(f"A {data.get('level')} needs a parent {PARENT_LEVEL.get(data.get('level'), '')}".strip())
        _apply_logframe(project, item, data)
    except (BadRequest, PostingError, ValueError) as error:
        return _error(error)
    db.session.add(item)
    db.session.flush()
    log_audit_trail('logframe_items', item.id, 'INSERT', new_values=_serialize_logframe(item), commit=False)
    db.session.commit()
    return jsonify(_serialize_logframe(item)), 201


@project_management_bp.route('/logframe/<int:item_id>', methods=['PUT'])
@check_permission('project_update')
def update_logframe_item(item_id):
    item = db.session.get(LogframeItem, item_id)
    project = _project(item.project_id) if item else None
    if project is None:
        return _not_found('Logframe item')
    old = _serialize_logframe(item)
    try:
        _editable(project)
        _apply_logframe(project, item, request.get_json(silent=True) or {})
    except (BadRequest, PostingError, ValueError) as error:
        db.session.rollback()
        return _error(error)
    log_audit_trail('logframe_items', item.id, 'UPDATE', old_values=old, new_values=_serialize_logframe(item),
                    commit=False)
    db.session.commit()
    return jsonify(_serialize_logframe(item))


@project_management_bp.route('/logframe/<int:item_id>', methods=['DELETE'])
@check_permission('project_update')
def delete_logframe_item(item_id):
    item = db.session.get(LogframeItem, item_id)
    project = _project(item.project_id) if item else None
    if project is None:
        return _not_found('Logframe item')
    if item.children or Indicator.query.filter_by(logframe_item_id=item.id).count():
        return jsonify({'message': 'Remove the sub-items and indicators of this row first'}), 409
    log_audit_trail('logframe_items', item.id, 'DELETE', old_values=_serialize_logframe(item), commit=False)
    db.session.delete(item)
    db.session.commit()
    return jsonify({'message': 'Logframe item deleted'})


# --------------------------------------------------------------------------- indicators
def _apply_indicator(project, indicator, data):
    if 'code' in data or indicator.code is None:
        code = str(data.get('code') or '').strip()
        if not code:
            raise BadRequest('code is required')
        clash = Indicator.query.filter_by(project_id=project.id, code=code).first()
        if clash is not None and clash is not indicator:
            raise BadRequest(f'Indicator {code} already exists in this project')
        indicator.code = code[:20]
    if 'name' in data or indicator.name is None:
        name = str(data.get('name') or '').strip()
        if not name:
            raise BadRequest('name is required')
        indicator.name = name[:300]
    if 'target_value' in data or indicator.target_value is None:
        indicator.target_value = _decimal(data.get('target_value'), 'target_value', required=True)
    if 'baseline_value' in data:
        indicator.baseline_value = _decimal(data['baseline_value'], 'baseline_value') or Decimal('0')
    elif indicator.baseline_value is None:
        indicator.baseline_value = Decimal('0')
    if Decimal(str(indicator.target_value)) == Decimal(str(indicator.baseline_value)):
        raise BadRequest('target_value must differ from baseline_value')
    if 'logframe_item_id' in data:
        if data['logframe_item_id'] in (None, ''):
            indicator.logframe_item_id = None
        else:
            item = db.session.get(LogframeItem, int(data['logframe_item_id']))
            if item is None or item.project_id != project.id:
                raise BadRequest('logframe_item_id must be a logframe item of this project')
            indicator.logframe_item_id = item.id
    for field in ('baseline_date', 'target_date'):
        if field in data:
            setattr(indicator, field, _date(data[field], field))
    for field, size in (('unit', 50), ('frequency', 20)):
        if field in data:
            setattr(indicator, field, (data[field] or '')[:size] or None)
    if 'means_of_verification' in data:
        indicator.means_of_verification = data['means_of_verification'] or None
    if 'is_active' in data:
        indicator.is_active = parse_bool(data['is_active'])


@project_management_bp.route('/<int:project_id>/indicators', methods=['GET'])
@check_permission('project_read')
def list_indicators(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    items = Indicator.query.filter_by(project_id=project.id).order_by(Indicator.code).all()
    return jsonify({'indicators': [project_service.indicator_status(i) for i in items]})


@project_management_bp.route('/<int:project_id>/indicators', methods=['POST'])
@check_permission('project_update')
def create_indicator(project_id):
    project = _project(project_id)
    if project is None:
        return _not_found()
    indicator = Indicator(project_id=project.id)
    try:
        _editable(project)
        _apply_indicator(project, indicator, request.get_json(silent=True) or {})
    except (BadRequest, PostingError, ValueError) as error:
        return _error(error)
    db.session.add(indicator)
    db.session.flush()
    log_audit_trail('indicators', indicator.id, 'INSERT', new_values={'code': indicator.code,
                                                                       'target': str(indicator.target_value)},
                    commit=False)
    db.session.commit()
    return jsonify(project_service.indicator_status(indicator)), 201


@project_management_bp.route('/indicators/<int:indicator_id>', methods=['PUT'])
@check_permission('project_update')
def update_indicator(indicator_id):
    indicator = db.session.get(Indicator, indicator_id)
    project = _project(indicator.project_id) if indicator else None
    if project is None:
        return _not_found('Indicator')
    old = {'target': str(indicator.target_value), 'baseline': str(indicator.baseline_value)}
    try:
        _editable(project)
        _apply_indicator(project, indicator, request.get_json(silent=True) or {})
    except (BadRequest, PostingError, ValueError) as error:
        db.session.rollback()
        return _error(error)
    log_audit_trail('indicators', indicator.id, 'UPDATE', old_values=old,
                    new_values={'target': str(indicator.target_value), 'baseline': str(indicator.baseline_value)},
                    commit=False)
    db.session.commit()
    return jsonify(project_service.indicator_status(indicator))


@project_management_bp.route('/indicators/<int:indicator_id>/measurements', methods=['POST'])
@check_permission('mel_update')
def add_measurement(indicator_id):
    indicator = db.session.get(Indicator, indicator_id)
    project = _project(indicator.project_id) if indicator else None
    if project is None:
        return _not_found('Indicator')
    data = request.get_json(silent=True) or {}
    try:
        _editable(project)
        measured_on = _date(data.get('measured_on'), 'measured_on', required=True)
        if measured_on > date.today():
            raise BadRequest('measured_on cannot be in the future')
        value = _decimal(data.get('value'), 'value', required=True)
    except (BadRequest, PostingError) as error:
        return _error(error)
    measurement = IndicatorMeasurement(indicator_id=indicator.id, measured_on=measured_on, value=value,
                                       notes=data.get('notes') or None, recorded_by=g.current_user.id)
    db.session.add(measurement)
    db.session.flush()
    log_audit_trail('indicator_measurements', measurement.id, 'INSERT',
                    new_values={'indicator': indicator.code, 'value': str(value),
                                'measured_on': measured_on.isoformat()}, commit=False)
    db.session.commit()
    db.session.refresh(indicator)
    return jsonify(project_service.indicator_status(indicator)), 201


@project_management_bp.route('/measurements/<int:measurement_id>', methods=['DELETE'])
@check_permission('mel_update')
def delete_measurement(measurement_id):
    measurement = db.session.get(IndicatorMeasurement, measurement_id)
    project = _project(measurement.indicator.project_id) if measurement else None
    if project is None:
        return _not_found('Measurement')
    try:
        _editable(project)
    except PostingError as error:
        return _error(error)
    log_audit_trail('indicator_measurements', measurement.id, 'DELETE',
                    old_values={'value': str(measurement.value), 'measured_on': measurement.measured_on.isoformat()},
                    commit=False)
    db.session.delete(measurement)
    db.session.commit()
    return jsonify({'message': 'Measurement deleted'})


# --------------------------------------------------------------------------- reports
@project_management_bp.route('/<int:project_id>/progress', methods=['GET'])
@check_permission('project_read')
def project_progress(project_id):
    project = _project(project_id)
    return jsonify(project_service.progress(project)) if project else _not_found()


@project_management_bp.route('/<int:project_id>/funding', methods=['GET'])
@check_permission('project_read')
def project_funding(project_id):
    project = _project(project_id)
    return jsonify(project_service.funding(project)) if project else _not_found()


@project_management_bp.route('/<int:project_id>/final-report', methods=['GET'])
@check_permission('project_read')
def project_final_report(project_id):
    project = _project(project_id)
    return jsonify(project_service.final_report(project)) if project else _not_found()
