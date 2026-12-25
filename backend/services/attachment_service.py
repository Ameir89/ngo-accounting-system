# backend/services/attachment_service.py
"""Supporting documents for transactions (G26).

Files are stored under UPLOAD_FOLDER/attachments with a random name; the
original name, size, type and SHA-256 are kept in the attachments table.
Only listed extensions are accepted, up to MAX_ATTACHMENT_BYTES (10 MB by
default).

Required attachments: the organization settings list the document types
(attachment_required_types, default "supplier_invoice,voucher") and the
amount from which the rule applies (attachment_required_threshold, 0 =
always). The approval or posting of such a document is refused (409) while
it has no attachment.
"""
import hashlib
import os
import uuid

from flask import current_app

from models import (db, Attachment, JournalEntry, PurchaseOrder, StaffAdvance, SupplierInvoice, Voucher,
                    BankStatement)
from services import posting_service as posting
from services.posting_service import PostingError

ENTITY_MODELS = {
    'journal_entry': JournalEntry,
    'supplier_invoice': SupplierInvoice,
    'voucher': Voucher,
    'advance': StaffAdvance,
    'purchase_order': PurchaseOrder,
    'bank_statement': BankStatement,
}
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'xlsx', 'xls', 'csv', 'docx', 'doc', 'txt'}
DEFAULT_MAX_BYTES = 10 * 1024 * 1024


def storage_dir():
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, 'uploads')
    path = os.path.join(base, 'attachments')
    os.makedirs(path, exist_ok=True)
    return path


def entity(entity_type, entity_id):
    model = ENTITY_MODELS.get(entity_type)
    if model is None:
        raise PostingError(f"entity_type must be one of {', '.join(sorted(ENTITY_MODELS))}")
    record = db.session.get(model, entity_id)
    if record is None:
        raise PostingError(f'{entity_type} {entity_id} not found', 404)
    return record


def is_locked(entity_type, record):
    """Attachments of a final document cannot be removed."""
    if entity_type == 'journal_entry':
        return record.is_posted
    if entity_type in ('supplier_invoice', 'voucher', 'advance'):
        return record.status not in ('draft',)
    return False


def save(file_storage, entity_type, entity_id, user, description=None):
    entity(entity_type, entity_id)
    filename = os.path.basename(file_storage.filename or '').strip()
    if not filename:
        raise PostingError('No file selected')
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in ALLOWED_EXTENSIONS:
        raise PostingError(f"File type .{extension} is not allowed ({', '.join(sorted(ALLOWED_EXTENSIONS))})")
    content = file_storage.read()
    limit = current_app.config.get('MAX_ATTACHMENT_BYTES', DEFAULT_MAX_BYTES)
    if len(content) > limit:
        raise PostingError(f'File is larger than {limit // (1024 * 1024)} MB', 413)
    if not content:
        raise PostingError('File is empty')
    stored_name = f'{uuid.uuid4().hex}.{extension}'
    with open(os.path.join(storage_dir(), stored_name), 'wb') as handle:
        handle.write(content)
    attachment = Attachment(
        entity_type=entity_type, entity_id=entity_id, filename=filename[:255], stored_name=stored_name,
        content_type=(file_storage.mimetype or 'application/octet-stream')[:100], size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(), description=(description or None),
        uploaded_by=user.id)
    db.session.add(attachment)
    db.session.flush()
    return attachment


def path_of(attachment):
    return os.path.join(storage_dir(), attachment.stored_name)


def delete(attachment):
    try:
        os.remove(path_of(attachment))
    except FileNotFoundError:
        pass
    db.session.delete(attachment)


def count(entity_type, entity_id):
    return Attachment.query.filter_by(entity_type=entity_type, entity_id=entity_id).count()


def required_types():
    settings = posting.organization_settings()
    raw = settings.attachment_required_types if settings else ''
    return {t.strip() for t in (raw or '').split(',') if t.strip()}


def require(entity_type, entity_id, base_amount):
    """Raise unless the document has the attachment its type and amount require."""
    if entity_type not in required_types():
        return
    settings = posting.organization_settings()
    threshold = posting.money(settings.attachment_required_threshold) if settings else posting.money(0)
    if posting.money(base_amount) < threshold:
        return
    if count(entity_type, entity_id) == 0:
        raise PostingError(f'Attach the supporting document before approving this {entity_type.replace("_", " ")}',
                           409)
