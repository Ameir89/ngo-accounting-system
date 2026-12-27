# Journal entries API
# backend/api/journals.py
"""Manual journal entries and their approval workflow (G12).

    draft --submit--> submitted --approve--> approved --post--> posted
      ^                   |                     |
      +------reject-------+---------------------+

* Only drafts can be edited or deleted.
* The preparer cannot approve or post their own entry (segregation of
  duties, on by default in the organization settings).
* Entries whose base-currency total reaches the approval threshold must be
  approved before posting; smaller ones can be posted once submitted.
* Posting checks the accounting period (G10) and base-currency balance (G16)
  in services.posting_service.
* Posted entries are never changed: they are reversed. With segregation of
  duties on, the reversal is created *submitted* and another user posts it
  (Phase 7); a rejected reversal can be resubmitted or deleted, not edited.
"""
from datetime import datetime, date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, request, jsonify, g
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from models import (
    db, JournalEntry, JournalEntryLine, JournalEntryType, Account, Currency, CostCenter, Project
)
from services.audit_service import log_audit_trail
from services import attachment_service, budget_control, dimensions as dimension_rules
from services import posting_service as posting
from services.posting_service import PostingError
from utils.decorators import check_permission
from services import scope_service


def _visible_entry(entry):
    """404 for an entry outside the user's data scope (G25)."""
    if not scope_service.entry_visible(entry):
        from flask import abort
        abort(404)
    return entry

from utils.numbering import save_with_unique_number

journals_bp = Blueprint('journals', __name__)

REVERSAL_PREFIX = 'REV:'
STATUSES = ('draft', 'submitted', 'approved', 'posted')
# Entries that follow the review workflow (system entries are posted directly)
EDITABLE_SOURCES = ('manual', 'import')


def _optional_int(value):
    """Convert an optional id coming from JSON/form input ('' or None -> None)."""
    if value is None or value == '':
        return None
    return int(value)


def _amount(value):
    """Convert an optional amount to Decimal ('' or None -> 0)."""
    if value is None or value == '':
        return Decimal('0')
    return Decimal(str(value))


def _error(message, status=400):
    return {'message': message}, status


def _user_name(user):
    return f"{user.first_name} {user.last_name}" if user else None


def _line_dimension_fields():
    """Line dimensions besides cost center and project (G14)."""
    return list(dimension_rules.DIMENSIONS)


def _validate_entry_payload(data):
    """Validate a create/update payload.

    Returns (values, None) on success or (None, (body, status)) on failure.
    Nothing is written to the database.
    """
    if not data.get('entry_date') or not data.get('description') or not data.get('lines'):
        return None, _error('Entry date, description, and lines are required')

    if not isinstance(data['lines'], list) or len(data['lines']) < 2:
        return None, _error('Journal entry must have at least 2 lines')

    try:
        entry_date = datetime.strptime(data['entry_date'], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None, _error('Invalid entry_date format. Use YYYY-MM-DD')

    # Manual API entries are always 'manual'; automated entries are created by services only.
    if data.get('entry_type', 'manual') != 'manual':
        return None, _error('Only manual journal entries can be created through this endpoint')

    reference_number = data.get('reference_number')
    if reference_number and str(reference_number).startswith(REVERSAL_PREFIX):
        return None, _error(f"reference_number cannot start with '{REVERSAL_PREFIX}' (reserved for reversals)")

    # Currency: default to the base currency of the organization settings
    try:
        currency_id = _optional_int(data.get('currency_id'))
    except (TypeError, ValueError):
        return None, _error('currency_id must be a numeric id')
    if currency_id is None:
        currency = posting.base_currency()
        if not currency:
            return None, _error('No base currency configured')
    else:
        currency = db.session.get(Currency, currency_id)
        if not currency or not currency.is_active:
            return None, _error(f'Currency {currency_id} not found or inactive')

    if posting.is_base(currency):
        exchange_rate = Decimal('1')
    elif data.get('exchange_rate') in (None, ''):
        exchange_rate = posting.rate_for(currency, entry_date)
        if exchange_rate is None:
            return None, _error(f'No exchange rate for {currency.code} on or before {entry_date.isoformat()}; '
                                'enter one or add it to the exchange rates')
    else:
        try:
            exchange_rate = Decimal(str(data.get('exchange_rate')))
        except (InvalidOperation, ValueError):
            return None, _error('Invalid exchange_rate')
        if exchange_rate <= 0:
            return None, _error('exchange_rate must be greater than zero')

    validated_lines = []
    for index, line_data in enumerate(data['lines'], start=1):
        if not isinstance(line_data, dict):
            return None, _error(f'Line {index}: invalid line format')

        try:
            account_id = _optional_int(line_data.get('account_id'))
            cost_center_id = _optional_int(line_data.get('cost_center_id'))
            project_id = _optional_int(line_data.get('project_id'))
            dimensions = {name: _optional_int(line_data.get(name)) for name in _line_dimension_fields()}
        except (TypeError, ValueError):
            return None, _error(f'Line {index}: account, cost center, project and other dimensions '
                                'must be numeric ids')

        if account_id is None:
            return None, _error(f'Line {index}: account_id is required')
        account = db.session.get(Account, account_id)
        if not account or not account.is_active:
            return None, _error(f'Line {index}: account {account_id} not found or inactive')
        if not account.is_postable:
            return None, _error(f'Line {index}: {account.code} {account.name} is a header account; '
                                'post to one of its sub-accounts')
        if cost_center_id is not None and not db.session.get(CostCenter, cost_center_id):
            return None, _error(f'Line {index}: cost center {cost_center_id} not found')
        if project_id is not None and not db.session.get(Project, project_id):
            return None, _error(f'Line {index}: project {project_id} not found')
        try:
            resolved = dimension_rules.resolve(account, entry_date, project_id=project_id, **dimensions)
        except dimension_rules.DimensionError as error:
            return None, _error(f'Line {index}: {error}')
        project_id = resolved.pop('project_id')
        dimensions = resolved

        try:
            debit = _amount(line_data.get('debit_amount'))
            credit = _amount(line_data.get('credit_amount'))
        except (InvalidOperation, ValueError):
            return None, _error(f'Line {index}: invalid amount')

        if debit < 0 or credit < 0:
            return None, _error(f'Line {index}: amounts cannot be negative')
        if debit > 0 and credit > 0:
            return None, _error(f'Line {index}: a line cannot have both debit and credit amounts')
        if debit == 0 and credit == 0:
            return None, _error(f'Line {index}: a line must have a debit or a credit amount')

        validated_lines.append({
            'account_id': account_id,
            'cost_center_id': cost_center_id,
            'project_id': project_id,
            'description': line_data.get('description'),
            'debit_amount': debit,
            'credit_amount': credit,
            'line_number': index,
            **dimensions,
        })

    total_debit = sum((line['debit_amount'] for line in validated_lines), Decimal('0'))
    total_credit = sum((line['credit_amount'] for line in validated_lines), Decimal('0'))

    if total_debit != total_credit:
        return None, _error('Total debits must equal total credits')
    if total_debit == 0:
        return None, _error('Journal entry cannot have zero amounts')

    try:
        posting.apply_base_amounts(validated_lines, exchange_rate)
    except PostingError as error:
        return None, _error(error.message, error.status)

    return {
        'entry_date': entry_date,
        'description': data['description'],
        'reference_number': reference_number,
        'currency': currency,
        'exchange_rate': exchange_rate,
        'lines': validated_lines,
        'total_debit': total_debit,
        'total_credit': total_credit,
    }, None


def _reversal_map(entries):
    refs = [f"{REVERSAL_PREFIX}{entry.entry_number}" for entry in entries]
    if not refs:
        return {}
    return {r.reference_number: r for r in JournalEntry.query.filter(JournalEntry.reference_number.in_(refs))}


def _serialize_entry(entry, message=None, reversals=None):
    if reversals is None:
        reversals = _reversal_map([entry])
    reversal = reversals.get(f"{REVERSAL_PREFIX}{entry.entry_number}")
    dimensions = _line_dimension_fields()
    lines = sorted(entry.lines, key=lambda l: l.line_number)
    body = {
        'id': entry.id,
        'entry_number': entry.entry_number,
        'entry_date': entry.entry_date.isoformat(),
        'description': entry.description,
        'entry_type': entry.entry_type.value,
        'source': entry.source,
        'status': entry.status,
        'reference_number': entry.reference_number,
        'total_debit': float(entry.total_debit),
        'total_credit': float(entry.total_credit),
        'base_total': float(sum((posting.money(l.base_debit) for l in lines), Decimal('0'))),
        'base_currency_code': posting.base_currency_code(),
        'currency_id': entry.currency_id,
        'currency_code': entry.currency.code,
        'exchange_rate': float(entry.exchange_rate),
        'is_posted': entry.is_posted,
        'requires_approval': posting.requires_approval(entry) if not entry.is_posted else None,
        'created_by': entry.created_by,
        'created_by_name': _user_name(entry.created_by_user),
        'created_at': entry.created_at.isoformat(),
        'submitted_by_name': _user_name(entry.submitter),
        'submitted_at': entry.submitted_at.isoformat() if entry.submitted_at else None,
        'approved_by_name': _user_name(entry.approver),
        'approved_at': entry.approved_at.isoformat() if entry.approved_at else None,
        'posted_by_name': _user_name(entry.poster),
        'posted_at': entry.posted_at.isoformat() if entry.posted_at else None,
        'review_notes': entry.review_notes,
        'is_reversal': bool(entry.reference_number and entry.reference_number.startswith(REVERSAL_PREFIX)),
        'reversed_by': {'id': reversal.id, 'entry_number': reversal.entry_number} if reversal else None,
        'lines': [{
            'id': line.id,
            'account_id': line.account_id,
            'account_code': line.account.code,
            'account_name': line.account.name,
            'cost_center_id': line.cost_center_id,
            'cost_center_name': line.cost_center.name if line.cost_center else None,
            'project_id': line.project_id,
            'project_name': line.project.name if line.project else None,
            'description': line.description,
            'debit_amount': float(line.debit_amount),
            'credit_amount': float(line.credit_amount),
            'base_debit': float(line.base_debit or 0),
            'base_credit': float(line.base_credit or 0),
            'line_number': line.line_number,
            **{name: getattr(line, name) for name in dimensions},
        } for line in lines],
    }
    if message:
        body['message'] = message
    return body


def _entry_audit_values(entry, lines_count=None):
    return {
        'entry_number': entry.entry_number,
        'entry_date': entry.entry_date.isoformat(),
        'description': entry.description,
        'total_debit': str(entry.total_debit),
        'status': entry.status,
        'is_posted': entry.is_posted,
        'lines_count': lines_count if lines_count is not None else len(entry.lines),
    }


def _posting_error(error):
    return jsonify({'message': error.message}), error.status


@journals_bp.route('', methods=['GET'])
@check_permission('journal_read')
def get_journal_entries():
    """List journal entries with pagination and filters (dates, type, status, is_posted)."""
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 20, type=int), 200)
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    entry_type = request.args.get('entry_type')
    is_posted = request.args.get('is_posted')
    status = request.args.get('status')

    # Everything the serializer touches is loaded in a fixed number of queries
    # (one per relationship), not one query per entry or line (G30).
    query = JournalEntry.query.options(
        selectinload(JournalEntry.lines).selectinload(JournalEntryLine.account),
        selectinload(JournalEntry.lines).selectinload(JournalEntryLine.cost_center),
        selectinload(JournalEntry.lines).selectinload(JournalEntryLine.project),
        selectinload(JournalEntry.currency),
        selectinload(JournalEntry.created_by_user),
        selectinload(JournalEntry.submitter),
        selectinload(JournalEntry.approver),
        selectinload(JournalEntry.poster),
    )
    query = scope_service.filter_journal_entries(query)
    try:
        if start_date:
            query = query.filter(JournalEntry.entry_date >= datetime.strptime(start_date, '%Y-%m-%d').date())
        if end_date:
            query = query.filter(JournalEntry.entry_date <= datetime.strptime(end_date, '%Y-%m-%d').date())
    except ValueError:
        return jsonify({'message': 'Invalid date format. Use YYYY-MM-DD'}), 400
    if entry_type:
        try:
            query = query.filter(JournalEntry.entry_type == JournalEntryType(entry_type))
        except ValueError:
            return jsonify({'message': f'Unknown entry_type {entry_type}'}), 400
    if is_posted is not None:
        query = query.filter(JournalEntry.is_posted == (is_posted.lower() == 'true'))
    if status:
        if status not in STATUSES:
            return jsonify({'message': f"status must be one of {', '.join(STATUSES)}"}), 400
        query = query.filter(JournalEntry.status == status)

    entries = query.order_by(JournalEntry.entry_date.desc(), JournalEntry.entry_number.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    reversals = _reversal_map(entries.items)

    return jsonify({
        'entries': [_serialize_entry(entry, reversals=reversals) for entry in entries.items],
        'total': entries.total,
        'pages': entries.pages,
        'current_page': page
    })


@journals_bp.route('', methods=['POST'])
@check_permission('journal_create')
def create_journal_entry():
    """Create a new draft journal entry"""
    values, error = _validate_entry_payload(request.get_json(silent=True) or {})
    if error:
        return jsonify(error[0]), error[1]

    def build(number):
        entry = JournalEntry(
            entry_number=number,
            entry_date=values['entry_date'],
            description=values['description'],
            entry_type=JournalEntryType.MANUAL,
            source='manual',
            status=posting.STATUS_DRAFT,
            reference_number=values['reference_number'],
            total_debit=values['total_debit'],
            total_credit=values['total_credit'],
            currency_id=values['currency'].id,
            exchange_rate=values['exchange_rate'],
            created_by=g.current_user.id
        )
        db.session.add(entry)
        db.session.flush()
        for line in values['lines']:
            db.session.add(JournalEntryLine(journal_entry_id=entry.id, **line))
        db.session.flush()
        # Same transaction as the entry: both are committed or neither is.
        log_audit_trail('journal_entries', entry.id, 'INSERT',
                        new_values=_entry_audit_values(entry, len(values['lines'])), commit=False)
        return entry

    try:
        journal_entry = save_with_unique_number(
            build, JournalEntry.entry_number, f"JE{values['entry_date'].strftime('%Y%m')}", 4)
    except IntegrityError:
        return jsonify({'message': 'Could not create journal entry. Please retry.'}), 409

    return jsonify(_serialize_entry(journal_entry, 'Journal entry created successfully')), 201


@journals_bp.route('/<int:entry_id>', methods=['GET'])
@check_permission('journal_read')
def get_journal_entry(entry_id):
    """Get a single journal entry with its lines"""
    return jsonify(_serialize_entry(_visible_entry(JournalEntry.query.get_or_404(entry_id))))


def _require_draft(entry, action):
    if entry.is_posted:
        return jsonify({'message': f'Posted journal entries cannot be {action}. Reverse the entry instead.'}), 400
    pending_reversal = entry.source == 'reversal' and action in ('submitted', 'deleted')
    if not pending_reversal and (entry.entry_type != JournalEntryType.MANUAL
                                 or entry.source not in EDITABLE_SOURCES):
        return jsonify({'message': f'Automated journal entries cannot be {action}'}), 400
    if entry.status != posting.STATUS_DRAFT:
        return jsonify({'message': f'Only draft entries can be {action}; this entry is {entry.status}. '
                                   'Reject it back to draft first.'}), 409
    return None


@journals_bp.route('/<int:entry_id>', methods=['PUT'])
@check_permission('journal_update')
def update_journal_entry(entry_id):
    """Replace a draft entry."""
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    refused = _require_draft(entry, 'modified')
    if refused:
        return refused

    values, error = _validate_entry_payload(request.get_json(silent=True) or {})
    if error:
        return jsonify(error[0]), error[1]

    old_values = _entry_audit_values(entry)
    entry.entry_date = values['entry_date']
    entry.description = values['description']
    entry.reference_number = values['reference_number']
    entry.currency_id = values['currency'].id
    entry.exchange_rate = values['exchange_rate']
    entry.total_debit = values['total_debit']
    entry.total_credit = values['total_credit']
    # The entry number keeps its original month prefix, even if the date moves.
    entry.lines.clear()
    db.session.flush()
    for line in values['lines']:
        entry.lines.append(JournalEntryLine(**line))
    db.session.flush()

    log_audit_trail('journal_entries', entry.id, 'UPDATE', old_values=old_values,
                    new_values=_entry_audit_values(entry, len(values['lines'])), commit=False)
    db.session.commit()

    return jsonify(_serialize_entry(entry, 'Journal entry updated successfully'))


@journals_bp.route('/<int:entry_id>/submit', methods=['POST'])
@check_permission('journal_create')
def submit_journal_entry(entry_id):
    """Send a draft for review."""
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    refused = _require_draft(entry, 'submitted')
    if refused:
        return refused
    entry.status = posting.STATUS_SUBMITTED
    entry.submitted_by = g.current_user.id
    entry.submitted_at = datetime.utcnow()
    log_audit_trail('journal_entries', entry.id, 'SUBMIT', old_values={'status': 'draft'},
                    new_values={'status': entry.status}, commit=False)
    db.session.commit()
    return jsonify(_serialize_entry(entry, 'Journal entry submitted for review'))


@journals_bp.route('/<int:entry_id>/approve', methods=['POST'])
@check_permission('journal_approve')
def approve_journal_entry(entry_id):
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    if entry.status != posting.STATUS_SUBMITTED:
        return jsonify({'message': f'Only submitted entries can be approved; this entry is {entry.status}'}), 409
    try:
        posting.check_reviewer(entry, g.current_user, 'approve')
        from services import approval_service
        approval_service.authorize('journal_entry', posting.entry_base_total(entry), g.current_user,
                                   'journal_entries', entry.id,
                                   org_unit_id=approval_service.document_unit([l.project_id for l in entry.lines]),
                                   preparer_id=entry.created_by)
    except PostingError as error:
        return _posting_error(error)
    data = request.get_json(silent=True) or {}
    entry.status = posting.STATUS_APPROVED
    entry.approved_by = g.current_user.id
    entry.approved_at = datetime.utcnow()
    if data.get('notes'):
        entry.review_notes = data['notes']
    log_audit_trail('journal_entries', entry.id, 'APPROVE', old_values={'status': 'submitted'},
                    new_values={'status': entry.status}, commit=False)
    db.session.commit()
    return jsonify(_serialize_entry(entry, 'Journal entry approved'))


@journals_bp.route('/<int:entry_id>/reject', methods=['POST'])
@check_permission('journal_approve')
def reject_journal_entry(entry_id):
    """Return a submitted or approved entry to draft with the reviewer's reason."""
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    if entry.status not in (posting.STATUS_SUBMITTED, posting.STATUS_APPROVED):
        return jsonify({'message': f'Only submitted or approved entries can be rejected; this entry is {entry.status}'}), 409
    reason = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    if not reason:
        return jsonify({'message': 'A reason is required to reject an entry'}), 400
    try:
        posting.check_reviewer(entry, g.current_user, 'review')
    except PostingError as error:
        return _posting_error(error)
    old_status = entry.status
    entry.status = posting.STATUS_DRAFT
    entry.review_notes = reason
    entry.approved_by = None
    entry.approved_at = None
    log_audit_trail('journal_entries', entry.id, 'REJECT', old_values={'status': old_status},
                    new_values={'status': entry.status, 'reason': reason}, commit=False)
    db.session.commit()
    return jsonify(_serialize_entry(entry, 'Journal entry returned to draft'))


@journals_bp.route('/<int:entry_id>/post', methods=['POST'])
@check_permission('journal_post')
def post_journal_entry(entry_id):
    """Post a submitted (or, above the threshold, approved) entry."""
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    try:
        attachment_service.require('journal_entry', entry.id, posting.entry_base_total(entry))
        warnings = budget_control.check_spending(_budget_items(entry))
        posting.post_entry(entry, g.current_user)
        warnings = warnings + list(getattr(entry, 'posting_warnings', None) or [])
    except PostingError as error:
        db.session.rollback()
        return _posting_error(error)
    db.session.commit()
    return jsonify({'message': 'Journal entry posted successfully', 'entry': _serialize_entry(entry),
                    'budget_warnings': warnings})


def _budget_items(entry):
    """(budget_line_id, base amount) of the lines tagged with a budget line."""
    return [(line.budget_line_id, posting.money(line.base_debit) - posting.money(line.base_credit))
            for line in entry.lines if line.budget_line_id is not None]


@journals_bp.route('/<int:entry_id>/reverse', methods=['POST'])
@check_permission('journal_post')
def reverse_journal_entry(entry_id):
    """Reverse a posted entry with a new entry that swaps debits and credits.

    The original entry stays untouched, so the audit trail shows both. The
    reversal date must be in an open period. With segregation of duties on
    (the default) the reversal is created submitted and must be posted (and,
    above the approval threshold, approved) by another user, like any manual
    entry; otherwise it is posted at once.
    """
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    data = request.get_json(silent=True) or {}

    if not entry.is_posted:
        return jsonify({'message': 'Only posted entries can be reversed. Edit or delete the draft instead.'}), 400
    if entry.reference_number and entry.reference_number.startswith(REVERSAL_PREFIX):
        return jsonify({'message': 'A reversal entry cannot itself be reversed'}), 400
    if entry.source == 'closing':
        return jsonify({'message': 'A year-end closing entry cannot be reversed here'}), 400
    existing = _reversal_map([entry]).get(f"{REVERSAL_PREFIX}{entry.entry_number}")
    if existing:
        return jsonify({'message': f'Entry already reversed by {existing.entry_number}'}), 400

    try:
        reversal_date = (datetime.strptime(data['reversal_date'], '%Y-%m-%d').date()
                         if data.get('reversal_date') else date.today())
    except (TypeError, ValueError):
        return jsonify({'message': 'Invalid reversal_date format. Use YYYY-MM-DD'}), 400
    if reversal_date < entry.entry_date:
        return jsonify({'message': 'reversal_date cannot be before the original entry date'}), 400

    reason = (data.get('reason') or '').strip()
    if not reason:
        return jsonify({'message': 'A reason is required to reverse an entry'}), 400

    lines = [{
        'account_id': line.account_id,
        'cost_center_id': line.cost_center_id,
        'project_id': line.project_id,
        'description': f"Reversal: {line.description}" if line.description else 'Reversal',
        'debit_amount': line.credit_amount,
        'credit_amount': line.debit_amount,
        # Same base amounts as the original, so the reversal cancels it exactly
        'base_debit': line.base_credit,
        'base_credit': line.base_debit,
        **{name: getattr(line, name) for name in _line_dimension_fields()},
    } for line in sorted(entry.lines, key=lambda l: l.line_number)]

    needs_reviewer = posting.segregation_enforced()
    try:
        reversal = posting.create_system_entry(
            reversal_date, f"Reversal of {entry.entry_number}: {reason}", lines, g.current_user,
            source='reversal', reference_number=f"{REVERSAL_PREFIX}{entry.entry_number}",
            currency=entry.currency, exchange_rate=entry.exchange_rate, commit=False,
            post=not needs_reviewer)
    except PostingError as error:
        db.session.rollback()
        return _posting_error(error)
    log_audit_trail('journal_entries', entry.id, 'REVERSED',
                    new_values={'reversal_entry_number': reversal.entry_number, 'reason': reason,
                                'reversal_date': reversal_date.isoformat(),
                                'status': reversal.status}, commit=False)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({'message': 'Could not create reversal entry. Please retry.'}), 409

    if needs_reviewer:
        message = (f'Reversal of {entry.entry_number} created and submitted; '
                   'another user must post it')
    else:
        message = f'Journal entry {entry.entry_number} reversed successfully'
    body = _serialize_entry(reversal, message)
    body['pending_review'] = needs_reviewer
    return jsonify(body), 201


@journals_bp.route('/<int:entry_id>/unpost', methods=['POST'])
@check_permission('journal_post')
def unpost_journal_entry(entry_id):
    """Disabled: un-posting rewrites the books. Use /reverse instead."""
    return jsonify({
        'message': 'Un-posting is not allowed. Reverse the entry with POST /journal-entries/<id>/reverse.'
    }), 410


@journals_bp.route('/<int:entry_id>', methods=['DELETE'])
@check_permission('journal_delete')
def delete_journal_entry(entry_id):
    """Delete a draft entry"""
    entry = _visible_entry(JournalEntry.query.get_or_404(entry_id))
    refused = _require_draft(entry, 'deleted')
    if refused:
        return refused

    log_audit_trail('journal_entries', entry_id, 'DELETE', old_values=_entry_audit_values(entry), commit=False)
    db.session.delete(entry)  # lines are removed by the delete-orphan cascade
    db.session.commit()

    return jsonify({'message': 'Journal entry deleted successfully'})
