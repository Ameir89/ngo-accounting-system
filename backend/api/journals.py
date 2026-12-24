# Journal entries API
# backend/api/journals.py
from flask import Blueprint, request, jsonify, g, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from sqlalchemy import extract, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from models import (
    db, JournalEntry, JournalEntryLine, JournalEntryType, Account, User,
    Currency, CostCenter, Project
)
from utils.decorators import check_permission
from services.audit_service import log_audit_trail
from utils.numbering import save_with_unique_number

journals_bp = Blueprint('journals', __name__)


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


@journals_bp.route('', methods=['GET'])
@check_permission('journal_read')
def get_journal_entries():
    """Get list of journal entries with pagination and filtering"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    entry_type = request.args.get('entry_type')
    is_posted = request.args.get('is_posted')
    
    query = JournalEntry.query.options(joinedload(JournalEntry.lines))
    
    if start_date:
        query = query.filter(JournalEntry.entry_date >= datetime.strptime(start_date, '%Y-%m-%d').date())
    if end_date:
        query = query.filter(JournalEntry.entry_date <= datetime.strptime(end_date, '%Y-%m-%d').date())
    if entry_type:
        query = query.filter(JournalEntry.entry_type == entry_type)
    if is_posted is not None:
        posted_bool = is_posted.lower() == 'true'
        query = query.filter(JournalEntry.is_posted == posted_bool)
    
    entries = query.order_by(JournalEntry.entry_date.desc(), JournalEntry.entry_number.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    # Reversal links of the whole page in one query (reference_number = 'REV:<number>')
    reversal_refs = [f"REV:{entry.entry_number}" for entry in entries.items]
    reversals = {
        reversal.reference_number: reversal
        for reversal in JournalEntry.query.filter(JournalEntry.reference_number.in_(reversal_refs or ['']))
    }

    entries_data = []
    for entry in entries.items:
        lines_data = []
        for line in entry.lines:
            lines_data.append({
                'id': line.id,
                'account_id': line.account_id,
                'account_name': line.account.name,
                'cost_center_id': line.cost_center_id,
                'cost_center_name': line.cost_center.name if line.cost_center else None,
                'project_id': line.project_id,
                'project_name': line.project.name if line.project else None,
                'description': line.description,
                'debit_amount': float(line.debit_amount),
                'credit_amount': float(line.credit_amount),
                'line_number': line.line_number
            })
        
        entries_data.append({
            'id': entry.id,
            'entry_number': entry.entry_number,
            'entry_date': entry.entry_date.isoformat(),
            'description': entry.description,
            'entry_type': entry.entry_type.value,
            'reference_number': entry.reference_number,
            'total_debit': float(entry.total_debit),
            'total_credit': float(entry.total_credit),
            'currency_code': entry.currency.code,
            'exchange_rate': float(entry.exchange_rate),
            'is_posted': entry.is_posted,
            'created_by_name': f"{entry.created_by_user.first_name} {entry.created_by_user.last_name}",
            'created_at': entry.created_at.isoformat(),
            'posted_at': entry.posted_at.isoformat() if entry.posted_at else None,
            'is_reversal': bool(entry.reference_number and entry.reference_number.startswith('REV:')),
            'reversed_by': ({'id': reversals[f"REV:{entry.entry_number}"].id,
                             'entry_number': reversals[f"REV:{entry.entry_number}"].entry_number}
                            if f"REV:{entry.entry_number}" in reversals else None),
            'lines': lines_data
        })
    
    return jsonify({
        'entries': entries_data,
        'total': entries.total,
        'pages': entries.pages,
        'current_page': page
    })

REVERSAL_PREFIX = 'REV:'


def _error(message, status=400):
    return {'message': message}, status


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

    # Currency: default to the base currency, never to a hardcoded id
    try:
        currency_id = _optional_int(data.get('currency_id'))
    except (TypeError, ValueError):
        return None, _error('currency_id must be a numeric id')
    if currency_id is None:
        currency = Currency.query.filter_by(is_base_currency=True).first()
        if not currency:
            return None, _error('No base currency configured')
    else:
        currency = db.session.get(Currency, currency_id)
        if not currency or not currency.is_active:
            return None, _error(f'Currency {currency_id} not found or inactive')

    try:
        exchange_rate = Decimal(str(data.get('exchange_rate', 1)))
    except (InvalidOperation, ValueError):
        return None, _error('Invalid exchange_rate')
    if currency.is_base_currency:
        exchange_rate = Decimal('1')
    elif exchange_rate <= 0:
        return None, _error('exchange_rate must be greater than zero')

    validated_lines = []
    for index, line_data in enumerate(data['lines'], start=1):
        if not isinstance(line_data, dict):
            return None, _error(f'Line {index}: invalid line format')

        try:
            account_id = _optional_int(line_data.get('account_id'))
            cost_center_id = _optional_int(line_data.get('cost_center_id'))
            project_id = _optional_int(line_data.get('project_id'))
        except (TypeError, ValueError):
            return None, _error(f'Line {index}: account, cost center and project must be numeric ids')

        if account_id is None:
            return None, _error(f'Line {index}: account_id is required')
        account = db.session.get(Account, account_id)
        if not account or not account.is_active:
            return None, _error(f'Line {index}: account {account_id} not found or inactive')
        if cost_center_id is not None and not db.session.get(CostCenter, cost_center_id):
            return None, _error(f'Line {index}: cost center {cost_center_id} not found')
        if project_id is not None and not db.session.get(Project, project_id):
            return None, _error(f'Line {index}: project {project_id} not found')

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
        })

    total_debit = sum((line['debit_amount'] for line in validated_lines), Decimal('0'))
    total_credit = sum((line['credit_amount'] for line in validated_lines), Decimal('0'))

    if total_debit != total_credit:
        return None, _error('Total debits must equal total credits')
    if total_debit == 0:
        return None, _error('Journal entry cannot have zero amounts')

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


def _serialize_entry(entry, message=None):
    reversal = _find_reversal(entry)
    body = {
        'id': entry.id,
        'entry_number': entry.entry_number,
        'entry_date': entry.entry_date.isoformat(),
        'description': entry.description,
        'entry_type': entry.entry_type.value,
        'reference_number': entry.reference_number,
        'total_debit': float(entry.total_debit),
        'total_credit': float(entry.total_credit),
        'currency_id': entry.currency_id,
        'currency_code': entry.currency.code,
        'exchange_rate': float(entry.exchange_rate),
        'is_posted': entry.is_posted,
        'posted_at': entry.posted_at.isoformat() if entry.posted_at else None,
        'created_by_name': f"{entry.created_by_user.first_name} {entry.created_by_user.last_name}",
        'created_at': entry.created_at.isoformat(),
        'is_reversal': bool(entry.reference_number and entry.reference_number.startswith(REVERSAL_PREFIX)),
        'reversed_by': {'id': reversal.id, 'entry_number': reversal.entry_number} if reversal else None,
        'lines': [{
            'id': line.id,
            'account_id': line.account_id,
            'account_name': line.account.name,
            'cost_center_id': line.cost_center_id,
            'cost_center_name': line.cost_center.name if line.cost_center else None,
            'project_id': line.project_id,
            'project_name': line.project.name if line.project else None,
            'description': line.description,
            'debit_amount': float(line.debit_amount),
            'credit_amount': float(line.credit_amount),
            'line_number': line.line_number,
        } for line in sorted(entry.lines, key=lambda l: l.line_number)],
    }
    if message:
        body['message'] = message
    return body


def _find_reversal(entry):
    """The entry that reverses `entry`, if any.

    The link is stored as reference_number = 'REV:<entry_number>' (no schema
    change needed; a reversal_of_id column can replace this once migrations exist).
    """
    return JournalEntry.query.filter_by(reference_number=f"{REVERSAL_PREFIX}{entry.entry_number}").first()


def _entry_audit_values(entry, lines_count=None):
    return {
        'entry_number': entry.entry_number,
        'entry_date': entry.entry_date.isoformat(),
        'description': entry.description,
        'total_debit': str(entry.total_debit),
        'is_posted': entry.is_posted,
        'lines_count': lines_count if lines_count is not None else len(entry.lines),
    }


@journals_bp.route('', methods=['POST'])
@check_permission('journal_create')
def create_journal_entry():
    """Create a new (draft, unposted) journal entry"""
    values, error = _validate_entry_payload(request.get_json(silent=True) or {})
    if error:
        return jsonify(error[0]), error[1]

    def build(number):
        entry = JournalEntry(
            entry_number=number,
            entry_date=values['entry_date'],
            description=values['description'],
            entry_type=JournalEntryType.MANUAL,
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
    return jsonify(_serialize_entry(JournalEntry.query.get_or_404(entry_id)))


@journals_bp.route('/<int:entry_id>', methods=['PUT'])
@check_permission('journal_update')
def update_journal_entry(entry_id):
    """Replace a draft (unposted) entry. Posted entries are immutable: reverse them instead."""
    entry = JournalEntry.query.get_or_404(entry_id)
    if entry.is_posted:
        return jsonify({'message': 'Posted journal entries cannot be modified. Reverse the entry instead.'}), 400
    if entry.entry_type != JournalEntryType.MANUAL:
        return jsonify({'message': 'Automated journal entries cannot be modified'}), 400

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


@journals_bp.route('/<int:entry_id>/post', methods=['POST'])
@check_permission('journal_post')
def post_journal_entry(entry_id):
    """Post a journal entry to make it final"""
    entry = JournalEntry.query.get_or_404(entry_id)

    if entry.is_posted:
        return jsonify({'message': 'Journal entry already posted'}), 400

    # Defence in depth: never post an unbalanced entry (e.g. imported or edited in the DB)
    lines_debit = sum((line.debit_amount or 0 for line in entry.lines), Decimal('0'))
    lines_credit = sum((line.credit_amount or 0 for line in entry.lines), Decimal('0'))
    if len(entry.lines) < 2 or lines_debit != lines_credit or lines_debit == 0:
        return jsonify({'message': 'Cannot post: entry lines are not balanced'}), 400

    entry.is_posted = True
    entry.posted_at = datetime.utcnow()

    log_audit_trail('journal_entries', entry.id, 'POST',
                    old_values={'is_posted': False},
                    new_values={'is_posted': True, 'posted_at': entry.posted_at.isoformat()},
                    commit=False)
    db.session.commit()

    return jsonify({'message': 'Journal entry posted successfully'})


@journals_bp.route('/<int:entry_id>/reverse', methods=['POST'])
@check_permission('journal_post')
def reverse_journal_entry(entry_id):
    """Reverse a posted entry with a new posted entry that swaps debits and credits.

    The original entry stays untouched, so the audit trail shows both.
    """
    entry = JournalEntry.query.get_or_404(entry_id)
    data = request.get_json(silent=True) or {}

    if not entry.is_posted:
        return jsonify({'message': 'Only posted entries can be reversed. Edit or delete the draft instead.'}), 400
    if entry.reference_number and entry.reference_number.startswith(REVERSAL_PREFIX):
        return jsonify({'message': 'A reversal entry cannot itself be reversed'}), 400
    existing = _find_reversal(entry)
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

    def build(number):
        now = datetime.utcnow()
        reversal = JournalEntry(
            entry_number=number,
            entry_date=reversal_date,
            description=f"Reversal of {entry.entry_number}: {reason}",
            entry_type=JournalEntryType.MANUAL,
            reference_number=f"{REVERSAL_PREFIX}{entry.entry_number}",
            total_debit=entry.total_credit,
            total_credit=entry.total_debit,
            currency_id=entry.currency_id,
            exchange_rate=entry.exchange_rate,
            created_by=g.current_user.id,
            is_posted=True,
            posted_at=now,
        )
        db.session.add(reversal)
        db.session.flush()
        for line in sorted(entry.lines, key=lambda l: l.line_number):
            db.session.add(JournalEntryLine(
                journal_entry_id=reversal.id,
                account_id=line.account_id,
                cost_center_id=line.cost_center_id,
                project_id=line.project_id,
                description=f"Reversal: {line.description}" if line.description else 'Reversal',
                debit_amount=line.credit_amount,
                credit_amount=line.debit_amount,
                line_number=line.line_number,
            ))
        db.session.flush()
        log_audit_trail('journal_entries', entry.id, 'REVERSED',
                        new_values={'reversal_entry_number': number, 'reason': reason,
                                    'reversal_date': reversal_date.isoformat()}, commit=False)
        log_audit_trail('journal_entries', reversal.id, 'INSERT',
                        new_values=_entry_audit_values(reversal, len(entry.lines)), commit=False)
        return reversal

    try:
        reversal = save_with_unique_number(
            build, JournalEntry.entry_number, f"JE{reversal_date.strftime('%Y%m')}", 4)
    except IntegrityError:
        return jsonify({'message': 'Could not create reversal entry. Please retry.'}), 409

    return jsonify(_serialize_entry(reversal, f'Journal entry {entry.entry_number} reversed successfully')), 201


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
    """Delete a journal entry (only if not posted)"""
    entry = JournalEntry.query.get_or_404(entry_id)

    if entry.is_posted:
        return jsonify({'message': 'Cannot delete posted journal entry'}), 400

    old_values = _entry_audit_values(entry)
    log_audit_trail('journal_entries', entry_id, 'DELETE', old_values=old_values, commit=False)
    db.session.delete(entry)  # lines are removed by the delete-orphan cascade
    db.session.commit()

    return jsonify({'message': 'Journal entry deleted successfully'})
