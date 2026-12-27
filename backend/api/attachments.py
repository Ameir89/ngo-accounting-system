# backend/api/attachments.py
"""Supporting documents attached to transactions (G26). See services.attachment_service."""
from flask import Blueprint, g, jsonify, request, send_file

from models import db, Attachment, User
from services import attachment_service, scope_service
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission

attachments_bp = Blueprint('attachments', __name__)


def _serialize(attachment):
    uploader = db.session.get(User, attachment.uploaded_by)
    return {
        'id': attachment.id, 'entity_type': attachment.entity_type, 'entity_id': attachment.entity_id,
        'filename': attachment.filename, 'content_type': attachment.content_type,
        'size_bytes': attachment.size_bytes, 'sha256': attachment.sha256, 'description': attachment.description,
        'uploaded_by': attachment.uploaded_by,
        'uploaded_by_name': f'{uploader.first_name} {uploader.last_name}' if uploader else None,
        'uploaded_at': attachment.uploaded_at.isoformat() if attachment.uploaded_at else None,
    }


def _visible_entity(entity_type, entity_id):
    """The document, or a PostingError (404 when it is outside the data scope:
    the document is not revealed)."""
    record = attachment_service.entity(entity_type, entity_id)
    if not scope_service.document_visible(entity_type, record):
        raise PostingError(f'{entity_type} {entity_id} not found', 404)
    return record


def _visible_attachment(attachment_id):
    """The attachment, or None when it does not exist or its document is
    outside the user's data scope."""
    attachment = db.session.get(Attachment, attachment_id)
    if attachment is None:
        return None
    if scope_service.is_limited():
        try:
            _visible_entity(attachment.entity_type, attachment.entity_id)
        except PostingError:
            return None
    return attachment


def _failed(error):
    db.session.rollback()
    return jsonify({'message': error.message}), error.status


@attachments_bp.route('', methods=['GET'])
@check_permission('attachment_read')
def list_attachments():
    entity_type = request.args.get('entity_type')
    entity_id = request.args.get('entity_id', type=int)
    if not entity_type or entity_id is None:
        return jsonify({'message': 'entity_type and entity_id are required'}), 400
    try:
        _visible_entity(entity_type, entity_id)
    except PostingError as error:
        return _failed(error)
    rows = Attachment.query.filter_by(entity_type=entity_type, entity_id=entity_id).order_by(Attachment.id).all()
    return jsonify({'attachments': [_serialize(a) for a in rows],
                    'required': entity_type in attachment_service.required_types()})


@attachments_bp.route('', methods=['POST'])
@check_permission('attachment_upload')
def upload_attachment():
    """multipart/form-data: entity_type, entity_id, file, description?"""
    upload = request.files.get('file')
    if upload is None:
        return jsonify({'message': 'No file uploaded'}), 400
    try:
        entity_id = int(request.form.get('entity_id', ''))
    except ValueError:
        return jsonify({'message': 'entity_id must be a numeric id'}), 400
    try:
        _visible_entity(request.form.get('entity_type', ''), entity_id)
        attachment = attachment_service.save(upload, request.form.get('entity_type', ''), entity_id,
                                             g.current_user, description=request.form.get('description'))
    except PostingError as error:
        return _failed(error)
    log_audit_trail('attachments', attachment.id, 'INSERT', new_values={
        'entity_type': attachment.entity_type, 'entity_id': attachment.entity_id,
        'filename': attachment.filename, 'sha256': attachment.sha256}, commit=False)
    db.session.commit()
    return jsonify(_serialize(attachment)), 201


@attachments_bp.route('/<int:attachment_id>/download', methods=['GET'])
@check_permission('attachment_read')
def download_attachment(attachment_id):
    attachment = _visible_attachment(attachment_id)
    if attachment is None:
        return jsonify({'message': 'Attachment not found'}), 404
    try:
        return send_file(attachment_service.path_of(attachment), mimetype=attachment.content_type,
                         as_attachment=True, download_name=attachment.filename)
    except FileNotFoundError:
        return jsonify({'message': 'The stored file is missing'}), 410


@attachments_bp.route('/<int:attachment_id>', methods=['DELETE'])
@check_permission('attachment_delete')
def delete_attachment(attachment_id):
    attachment = _visible_attachment(attachment_id)
    if attachment is None:
        return jsonify({'message': 'Attachment not found'}), 404
    try:
        record = attachment_service.entity(attachment.entity_type, attachment.entity_id)
    except PostingError:
        record = None
    if record is not None and attachment_service.is_locked(attachment.entity_type, record):
        return jsonify({'message': 'Attachments of a posted or approved document are kept as evidence'}), 409
    log_audit_trail('attachments', attachment.id, 'DELETE', old_values=_serialize(attachment), commit=False)
    attachment_service.delete(attachment)
    db.session.commit()
    return jsonify({'message': 'Attachment deleted'})
