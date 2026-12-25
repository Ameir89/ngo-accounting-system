# backend/api/treasury.py
"""Treasury (G18): bank accounts, receipt/payment vouchers, bank statement
import and reconciliation, staff advances.

Every movement posts through services.posting_service, so periods, base
amounts and balance checks apply. Approvals follow segregation of duties:
the preparer of a voucher or advance cannot approve it.

Vouchers   draft --approve--> posted (or draft --cancel--> cancelled)
           receipt: Dr bank / Cr lines      payment: Dr lines / Cr bank
Advances   draft --approve--> issued (Dr advances 1130 / Cr bank)
           --settle--> expenses (Dr expense / Cr advances)
           --refund--> unspent cash back (Dr bank / Cr advances)
           settled once expenses + refunds = amount
Statements imported as JSON lines or a CSV file (date, description,
           reference, amount or debit/credit); lines are matched with ledger
           lines of the bank's account automatically (same amount, date
           within 5 days) or by hand.
"""
import csv
import io
from datetime import datetime, date, timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request
from sqlalchemy import func

from models import (db, Account, AccountType, BankAccount, BankStatement, BankStatementLine, CostCenter,
                    Currency, JournalEntry, JournalEntryLine, Project, StaffAdvance, Voucher, VoucherLine)
from services import attachment_service, budget_control, dimensions as dimension_rules
from services import approval_service
from services import posting_service as posting
from services.audit_service import log_audit_trail
from services.posting_service import PostingError
from utils.decorators import check_permission
from utils.numbering import next_number

treasury_bp = Blueprint('treasury', __name__)

MATCH_WINDOW_DAYS = 5


# --------------------------------------------------------------------------- helpers
def _failed(error):
    db.session.rollback()
    return jsonify({'message': error.message}), error.status


def _date(value, field):
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise PostingError(f'{field} must be a date (YYYY-MM-DD)')


def _money(value, field):
    try:
        amount = posting.money(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        raise PostingError(f'{field} must be a number')
    return amount


def _id(value, field):
    if value in (None, ''):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise PostingError(f'{field} must be a numeric id')


def _bank(bank_account_id):
    bank = db.session.get(BankAccount, _id(bank_account_id, 'bank_account_id')) if bank_account_id else None
    if bank is None or not bank.is_active:
        raise PostingError('bank_account_id is required and must be an active bank account')
    return bank


def _rate(currency, on_date, given=None):
    if posting.is_base(currency):
        return Decimal('1')
    if given not in (None, ''):
        try:
            rate = Decimal(str(given))
        except (InvalidOperation, ValueError):
            raise PostingError('exchange_rate must be a number')
    else:
        rate = posting.rate_for(currency, on_date)
    if rate is None or rate <= 0:
        raise PostingError(f'No exchange rate for {currency.code} on {on_date.isoformat()}')
    return rate


def _lines(raw_lines, on_date, exclude_account_id=None):
    """Validated voucher/settlement lines."""
    if not isinstance(raw_lines, list) or not raw_lines:
        raise PostingError('At least one line is required')
    result = []
    for number, raw in enumerate(raw_lines, start=1):
        if not isinstance(raw, dict):
            raise PostingError(f'Line {number}: invalid line format')
        account = db.session.get(Account, _id(raw.get('account_id'), f'Line {number}: account_id') or -1)
        if account is None or not account.is_active or not account.is_postable:
            raise PostingError(f'Line {number}: account not found, inactive or a header account')
        if exclude_account_id is not None and account.id == exclude_account_id:
            raise PostingError(f'Line {number}: the bank account itself cannot be a voucher line')
        amount = _money(raw.get('amount'), f'Line {number}: amount')
        if amount <= 0:
            raise PostingError(f'Line {number}: amount must be positive')
        cost_center_id = _id(raw.get('cost_center_id'), f'Line {number}: cost_center_id')
        if cost_center_id is not None and not db.session.get(CostCenter, cost_center_id):
            raise PostingError(f'Line {number}: cost center not found')
        project_id = _id(raw.get('project_id'), f'Line {number}: project_id')
        if project_id is not None and not db.session.get(Project, project_id):
            raise PostingError(f'Line {number}: project not found')
        try:
            dims = dimension_rules.resolve(account, on_date, project_id=project_id, **{
                name: _id(raw.get(name), f'Line {number}: {name}') for name in dimension_rules.DIMENSIONS})
        except dimension_rules.DimensionError as error:
            raise PostingError(f'Line {number}: {error}')
        result.append({'line_number': number, 'account_id': account.id, 'amount': amount,
                       'description': raw.get('description') or None, 'cost_center_id': cost_center_id, **dims})
    return result


def _entry_ref(entry):
    return {'id': entry.id, 'entry_number': entry.entry_number} if entry else None


def _gl_line(row, side):
    """Posting line dict from a validated document line; side 'debit' or 'credit'."""
    return {
        'account_id': row['account_id'],
        'debit_amount': row['amount'] if side == 'debit' else 0,
        'credit_amount': row['amount'] if side == 'credit' else 0,
        'description': row.get('description'),
        'cost_center_id': row.get('cost_center_id'), 'project_id': row.get('project_id'),
        'grant_id': row.get('grant_id'), 'activity_id': row.get('activity_id'),
        'budget_line_id': row.get('budget_line_id'),
    }


def _budget_items(rows, rate, side='debit'):
    """Spending to check: expense lines with a budget line, signed by side."""
    sign = Decimal('1') if side == 'debit' else Decimal('-1')
    return [(r['budget_line_id'], posting.money(r['amount'] * rate) * sign) for r in rows if r.get('budget_line_id')]


# --------------------------------------------------------------------------- bank accounts
def _serialize_bank(bank):
    return {'id': bank.id, 'name': bank.name, 'account_id': bank.account_id, 'account_code': bank.account.code,
            'account_name': bank.account.name, 'bank_name': bank.bank_name, 'account_number': bank.account_number,
            'currency_id': bank.currency_id, 'currency_code': bank.currency.code, 'is_active': bank.is_active,
            'ledger_balance': float(_ledger_balance(bank, date.today()))}


@treasury_bp.route('/bank-accounts', methods=['GET'])
@check_permission('bank_account_read')
def list_bank_accounts():
    banks = BankAccount.query.order_by(BankAccount.name).all()
    return jsonify({'bank_accounts': [_serialize_bank(b) for b in banks]})


@treasury_bp.route('/bank-accounts', methods=['POST'])
@check_permission('bank_account_manage')
def create_bank_account():
    data = request.get_json(silent=True) or {}
    try:
        if not (data.get('name') or '').strip():
            raise PostingError('name is required')
        account = db.session.get(Account, _id(data.get('account_id'), 'account_id') or -1)
        if account is None or account.account_type != AccountType.ASSET or not account.is_postable:
            raise PostingError('account_id must be a postable asset account (cash or bank)')
        if BankAccount.query.filter_by(account_id=account.id).first():
            raise PostingError('That ledger account already belongs to a bank account', 409)
        currency = (db.session.get(Currency, _id(data.get('currency_id'), 'currency_id'))
                    if data.get('currency_id') else posting.base_currency())
        if currency is None:
            raise PostingError('Invalid currency')
    except PostingError as error:
        return _failed(error)
    bank = BankAccount(name=data['name'].strip(), account_id=account.id, bank_name=data.get('bank_name'),
                       account_number=data.get('account_number'), currency_id=currency.id)
    db.session.add(bank)
    db.session.flush()
    log_audit_trail('bank_accounts', bank.id, 'INSERT', new_values={'name': bank.name, 'account': account.code},
                    commit=False)
    db.session.commit()
    return jsonify(_serialize_bank(bank)), 201


@treasury_bp.route('/bank-accounts/<int:bank_id>', methods=['PUT'])
@check_permission('bank_account_manage')
def update_bank_account(bank_id):
    bank = BankAccount.query.get_or_404(bank_id)
    data = request.get_json(silent=True) or {}
    for field in ('name', 'bank_name', 'account_number'):
        if field in data:
            setattr(bank, field, data[field])
    if 'is_active' in data:
        from utils.query_params import parse_bool
        bank.is_active = parse_bool(data['is_active'])
    db.session.commit()
    return jsonify(_serialize_bank(bank))


# --------------------------------------------------------------------------- vouchers
def _serialize_voucher(voucher):
    return {
        'id': voucher.id, 'voucher_number': voucher.voucher_number, 'voucher_type': voucher.voucher_type,
        'voucher_date': voucher.voucher_date.isoformat(), 'bank_account_id': voucher.bank_account_id,
        'bank_account_name': voucher.bank_account.name, 'currency_code': voucher.bank_account.currency.code,
        'counterparty': voucher.counterparty, 'description': voucher.description,
        'reference_number': voucher.reference_number, 'amount': float(voucher.amount),
        'exchange_rate': float(voucher.exchange_rate), 'status': voucher.status,
        'journal_entry': _entry_ref(voucher.journal_entry), 'created_by': voucher.created_by,
        'approved_by': voucher.approved_by,
        'approved_at': voucher.approved_at.isoformat() if voucher.approved_at else None,
        'attachments': attachment_service.count('voucher', voucher.id),
        'lines': [{'id': l.id, 'line_number': l.line_number, 'account_id': l.account_id,
                   'account_code': l.account.code, 'account_name': l.account.name, 'description': l.description,
                   'amount': float(l.amount), 'cost_center_id': l.cost_center_id, 'project_id': l.project_id,
                   'grant_id': l.grant_id, 'activity_id': l.activity_id, 'budget_line_id': l.budget_line_id}
                  for l in voucher.lines],
    }


@treasury_bp.route('/vouchers', methods=['GET'])
@check_permission('voucher_read')
def list_vouchers():
    query = Voucher.query
    for field in ('voucher_type', 'status'):
        if request.args.get(field):
            query = query.filter(getattr(Voucher, field) == request.args[field])
    if request.args.get('bank_account_id'):
        query = query.filter(Voucher.bank_account_id == request.args.get('bank_account_id', type=int))
    page = query.order_by(Voucher.voucher_date.desc(), Voucher.id.desc()).paginate(
        page=request.args.get('page', 1, type=int), per_page=min(request.args.get('per_page', 20, type=int), 200),
        error_out=False)
    return jsonify({'vouchers': [_serialize_voucher(v) for v in page.items], 'total': page.total,
                    'pages': page.pages, 'current_page': page.page})


@treasury_bp.route('/vouchers', methods=['POST'])
@check_permission('voucher_create')
def create_voucher():
    data = request.get_json(silent=True) or {}
    try:
        voucher_type = data.get('voucher_type')
        if voucher_type not in ('receipt', 'payment'):
            raise PostingError("voucher_type must be 'receipt' or 'payment'")
        if not (data.get('description') or '').strip():
            raise PostingError('description is required')
        voucher_date = _date(data.get('voucher_date'), 'voucher_date')
        bank = _bank(data.get('bank_account_id'))
        rate = _rate(bank.currency, voucher_date, data.get('exchange_rate'))
        lines = _lines(data.get('lines'), voucher_date, exclude_account_id=bank.account_id)
    except PostingError as error:
        return _failed(error)
    prefix = 'RV' if voucher_type == 'receipt' else 'PV'
    voucher = Voucher(
        voucher_number=next_number(Voucher.voucher_number, f"{prefix}{voucher_date.strftime('%Y%m')}", 4),
        voucher_type=voucher_type, voucher_date=voucher_date, bank_account_id=bank.id,
        counterparty=data.get('counterparty'), description=data['description'].strip(),
        reference_number=data.get('reference_number'),
        amount=sum((l['amount'] for l in lines), Decimal('0')), exchange_rate=rate, status='draft',
        created_by=g.current_user.id)
    for line in lines:
        voucher.lines.append(VoucherLine(**line))
    db.session.add(voucher)
    db.session.flush()
    log_audit_trail('vouchers', voucher.id, 'INSERT', new_values={
        'voucher_number': voucher.voucher_number, 'type': voucher_type, 'amount': str(voucher.amount)}, commit=False)
    db.session.commit()
    return jsonify(_serialize_voucher(voucher)), 201


@treasury_bp.route('/vouchers/<int:voucher_id>', methods=['GET'])
@check_permission('voucher_read')
def get_voucher(voucher_id):
    return jsonify(_serialize_voucher(Voucher.query.get_or_404(voucher_id)))


@treasury_bp.route('/vouchers/<int:voucher_id>/approve', methods=['POST'])
@check_permission('voucher_approve')
def approve_voucher(voucher_id):
    """Approve and post a draft voucher."""
    voucher = Voucher.query.get_or_404(voucher_id)
    try:
        if voucher.status != 'draft':
            raise PostingError(f'Only draft vouchers can be approved; this voucher is {voucher.status}', 409)
        posting.check_reviewer_id(voucher.created_by, g.current_user, 'approve', 'voucher')
        rate = Decimal(str(voucher.exchange_rate))
        approval_service.authorize('voucher', posting.money(voucher.amount * rate), g.current_user, 'vouchers',
                                   voucher.id,
                                   org_unit_id=approval_service.document_unit([l.project_id for l in voucher.lines]),
                                   preparer_id=voucher.created_by)
        attachment_service.require('voucher', voucher.id, voucher.amount * rate)
        rows = [{'account_id': l.account_id, 'amount': l.amount, 'description': l.description,
                 'cost_center_id': l.cost_center_id, 'project_id': l.project_id, 'grant_id': l.grant_id,
                 'activity_id': l.activity_id, 'budget_line_id': l.budget_line_id} for l in voucher.lines]
        line_side = 'debit' if voucher.voucher_type == 'payment' else 'credit'
        warnings = budget_control.check_spending(_budget_items(rows, rate, line_side))
        bank_line = {'account_id': voucher.bank_account.account_id,
                     'debit_amount': voucher.amount if voucher.voucher_type == 'receipt' else 0,
                     'credit_amount': voucher.amount if voucher.voucher_type == 'payment' else 0,
                     'description': f'{voucher.voucher_number} {voucher.counterparty or ""}'.strip()}
        entry = posting.create_system_entry(
            voucher.voucher_date, f'{voucher.voucher_number}: {voucher.description}',
            [_gl_line(r, line_side) for r in rows] + [bank_line], g.current_user, source='voucher',
            reference_number=f'VOU:{voucher.voucher_number}', currency=voucher.bank_account.currency,
            exchange_rate=rate, commit=False)
    except PostingError as error:
        return _failed(error)
    voucher.status = 'posted'
    voucher.journal_entry_id = entry.id
    voucher.approved_by = g.current_user.id
    voucher.approved_at = datetime.utcnow()
    log_audit_trail('vouchers', voucher.id, 'APPROVE', old_values={'status': 'draft'},
                    new_values={'status': 'posted', 'entry': entry.entry_number}, commit=False)
    db.session.commit()
    body = _serialize_voucher(voucher)
    body['budget_warnings'] = warnings
    return jsonify(body)


@treasury_bp.route('/vouchers/<int:voucher_id>/cancel', methods=['POST'])
@check_permission('voucher_create')
def cancel_voucher(voucher_id):
    voucher = Voucher.query.get_or_404(voucher_id)
    if voucher.status != 'draft':
        return jsonify({'message': 'Only draft vouchers can be cancelled; reverse the posted entry instead'}), 409
    voucher.status = 'cancelled'
    log_audit_trail('vouchers', voucher.id, 'CANCEL', old_values={'status': 'draft'},
                    new_values={'status': 'cancelled'}, commit=False)
    db.session.commit()
    return jsonify(_serialize_voucher(voucher))


# --------------------------------------------------------------------------- statements & reconciliation
def _ledger_lines_query(bank, as_of_date):
    query = db.session.query(JournalEntryLine, JournalEntry).join(
        JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(JournalEntryLine.account_id == bank.account_id, JournalEntry.is_posted.is_(True),
             JournalEntry.entry_date <= as_of_date)
    if not posting.is_base(bank.currency):
        query = query.filter(JournalEntry.currency_id == bank.currency_id)
    return query


def _signed(line, bank):
    """Line amount in the bank's currency, money in positive."""
    if posting.is_base(bank.currency):
        return posting.money(line.base_debit) - posting.money(line.base_credit)
    return posting.money(line.debit_amount) - posting.money(line.credit_amount)


def _ledger_balance(bank, as_of_date):
    return sum((_signed(line, bank) for line, _ in _ledger_lines_query(bank, as_of_date).all()), Decimal('0'))


def _serialize_statement(statement, with_lines=True):
    body = {'id': statement.id, 'bank_account_id': statement.bank_account_id,
            'statement_date': statement.statement_date.isoformat(),
            'opening_balance': float(statement.opening_balance), 'closing_balance': float(statement.closing_balance),
            'filename': statement.filename, 'line_count': len(statement.lines),
            'matched_count': sum(1 for l in statement.lines if l.matched_line_id)}
    if with_lines:
        body['lines'] = [{'id': l.id, 'transaction_date': l.transaction_date.isoformat(),
                          'description': l.description, 'reference': l.reference, 'amount': float(l.amount),
                          'matched_line_id': l.matched_line_id} for l in statement.lines]
    return body


def _parse_statement_rows(rows):
    parsed = []
    for number, row in enumerate(rows, start=1):
        row = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
               for k, v in row.items() if k is not None}
        when = _date(row.get('date') or row.get('transaction_date'), f'Row {number}: date')
        if row.get('amount') not in (None, ''):
            amount = _money(row['amount'], f'Row {number}: amount')
        else:
            credit = _money(row.get('credit') or 0, f'Row {number}: credit')
            debit = _money(row.get('debit') or 0, f'Row {number}: debit')
            amount = credit - debit  # bank statement: credit = money in
        if amount == 0:
            raise PostingError(f'Row {number}: amount is zero')
        parsed.append({'transaction_date': when, 'description': (row.get('description') or '')[:300] or None,
                       'reference': (str(row.get('reference') or '')[:100]) or None, 'amount': amount})
    if not parsed:
        raise PostingError('The statement has no lines')
    return parsed


@treasury_bp.route('/bank-accounts/<int:bank_id>/statements', methods=['POST'])
@check_permission('bank_reconcile')
def import_statement(bank_id):
    """Import a statement: JSON {statement_date, opening_balance, closing_balance, lines:[...]}
    or multipart with a CSV `file` and the same fields as form values."""
    bank = BankAccount.query.get_or_404(bank_id)
    try:
        if request.files.get('file'):
            upload = request.files['file']
            text = upload.read().decode('utf-8-sig')
            rows = list(csv.DictReader(io.StringIO(text)))
            fields, filename = request.form, upload.filename
        else:
            fields = request.get_json(silent=True) or {}
            rows, filename = fields.get('lines') or [], None
        statement_date = _date(fields.get('statement_date'), 'statement_date')
        closing = _money(fields.get('closing_balance'), 'closing_balance')
        opening = _money(fields.get('opening_balance') or 0, 'opening_balance')
        lines = _parse_statement_rows(rows)
        if opening + sum((l['amount'] for l in lines), Decimal('0')) != closing:
            raise PostingError('Opening balance plus the lines does not equal the closing balance')
        if BankStatement.query.filter_by(bank_account_id=bank.id, statement_date=statement_date).first():
            raise PostingError('A statement for this date is already imported', 409)
    except PostingError as error:
        return _failed(error)
    except UnicodeDecodeError:
        return jsonify({'message': 'The file must be UTF-8 CSV'}), 400
    statement = BankStatement(bank_account_id=bank.id, statement_date=statement_date, opening_balance=opening,
                              closing_balance=closing, filename=filename, imported_by=g.current_user.id)
    for line in lines:
        statement.lines.append(BankStatementLine(**line))
    db.session.add(statement)
    db.session.flush()
    log_audit_trail('bank_statements', statement.id, 'IMPORT', new_values={
        'bank_account_id': bank.id, 'statement_date': statement_date.isoformat(), 'lines': len(lines)}, commit=False)
    db.session.commit()
    return jsonify(_serialize_statement(statement)), 201


@treasury_bp.route('/bank-accounts/<int:bank_id>/statements', methods=['GET'])
@check_permission('bank_account_read')
def list_statements(bank_id):
    BankAccount.query.get_or_404(bank_id)
    statements = BankStatement.query.filter_by(bank_account_id=bank_id).order_by(
        BankStatement.statement_date.desc()).all()
    return jsonify({'statements': [_serialize_statement(s, with_lines=False) for s in statements]})


@treasury_bp.route('/statements/<int:statement_id>', methods=['GET'])
@check_permission('bank_account_read')
def get_statement(statement_id):
    return jsonify(_serialize_statement(BankStatement.query.get_or_404(statement_id)))


def _matched_ids():
    return {row[0] for row in db.session.query(BankStatementLine.matched_line_id).filter(
        BankStatementLine.matched_line_id.isnot(None)).all()}


@treasury_bp.route('/statements/<int:statement_id>/auto-match', methods=['POST'])
@check_permission('bank_reconcile')
def auto_match(statement_id):
    statement = BankStatement.query.get_or_404(statement_id)
    bank = statement.bank_account
    taken = _matched_ids()
    candidates = [(line, entry) for line, entry in
                  _ledger_lines_query(bank, statement.statement_date + timedelta(days=MATCH_WINDOW_DAYS)).all()
                  if line.id not in taken]
    matched = 0
    for statement_line in statement.lines:
        if statement_line.matched_line_id:
            continue
        options = [(abs((entry.entry_date - statement_line.transaction_date).days), line)
                   for line, entry in candidates
                   if line.id not in taken and _signed(line, bank) == posting.money(statement_line.amount)
                   and abs((entry.entry_date - statement_line.transaction_date).days) <= MATCH_WINDOW_DAYS]
        if not options:
            continue
        options.sort(key=lambda o: (o[0], o[1].id))
        best = options[0][1]
        statement_line.matched_line_id = best.id
        statement_line.matched_at = datetime.utcnow()
        statement_line.matched_by = g.current_user.id
        taken.add(best.id)
        matched += 1
    db.session.commit()
    body = _serialize_statement(statement)
    body['newly_matched'] = matched
    return jsonify(body)


@treasury_bp.route('/statement-lines/<int:line_id>/match', methods=['POST'])
@check_permission('bank_reconcile')
def match_line(line_id):
    statement_line = BankStatementLine.query.get_or_404(line_id)
    bank = statement_line.statement.bank_account
    data = request.get_json(silent=True) or {}
    try:
        if statement_line.matched_line_id:
            raise PostingError('This statement line is already matched; unmatch it first', 409)
        ledger_line = db.session.get(JournalEntryLine, _id(data.get('journal_entry_line_id'),
                                                             'journal_entry_line_id') or -1)
        if ledger_line is None or ledger_line.account_id != bank.account_id \
                or not ledger_line.journal_entry.is_posted:
            raise PostingError("journal_entry_line_id must be a posted line of this bank's ledger account")
        if ledger_line.id in _matched_ids():
            raise PostingError('That ledger line is already matched', 409)
        if _signed(ledger_line, bank) != posting.money(statement_line.amount):
            raise PostingError('Amounts differ; record the difference (fees, interest) with a voucher first')
    except PostingError as error:
        return _failed(error)
    statement_line.matched_line_id = ledger_line.id
    statement_line.matched_at = datetime.utcnow()
    statement_line.matched_by = g.current_user.id
    db.session.commit()
    return jsonify({'id': statement_line.id, 'matched_line_id': ledger_line.id})


@treasury_bp.route('/statement-lines/<int:line_id>/unmatch', methods=['POST'])
@check_permission('bank_reconcile')
def unmatch_line(line_id):
    statement_line = BankStatementLine.query.get_or_404(line_id)
    statement_line.matched_line_id = None
    statement_line.matched_at = None
    statement_line.matched_by = None
    db.session.commit()
    return jsonify({'id': statement_line.id, 'matched_line_id': None})


@treasury_bp.route('/bank-accounts/<int:bank_id>/reconciliation', methods=['GET'])
@check_permission('bank_account_read')
def reconciliation(bank_id):
    """Bank reconciliation as of a date.

    adjusted statement = statement balance + ledger items not on the statement
    adjusted ledger    = ledger balance + statement items not in the ledger
    The account is reconciled when both agree.
    """
    bank = BankAccount.query.get_or_404(bank_id)
    try:
        as_of = _date(request.args['as_of_date'], 'as_of_date') if request.args.get('as_of_date') else date.today()
    except PostingError as error:
        return _failed(error)
    statement = BankStatement.query.filter(BankStatement.bank_account_id == bank.id,
                                           BankStatement.statement_date <= as_of).order_by(
        BankStatement.statement_date.desc()).first()
    taken = _matched_ids()
    ledger_rows = _ledger_lines_query(bank, as_of).all()
    ledger_balance = sum((_signed(l, bank) for l, _ in ledger_rows), Decimal('0'))
    outstanding = [{'journal_entry_line_id': l.id, 'entry_number': e.entry_number,
                    'entry_date': e.entry_date.isoformat(), 'description': l.description or e.description,
                    'amount': float(_signed(l, bank))} for l, e in ledger_rows if l.id not in taken]
    unmatched_statement = [
        {'id': sl.id, 'transaction_date': sl.transaction_date.isoformat(), 'description': sl.description,
         'reference': sl.reference, 'amount': float(sl.amount)}
        for sl in BankStatementLine.query.join(BankStatement).filter(
            BankStatement.bank_account_id == bank.id, BankStatementLine.transaction_date <= as_of,
            BankStatementLine.matched_line_id.is_(None)).order_by(BankStatementLine.transaction_date).all()]
    statement_balance = posting.money(statement.closing_balance) if statement else None
    adjusted_statement = adjusted_ledger = None
    if statement_balance is not None:
        adjusted_statement = statement_balance + sum((Decimal(str(o['amount'])) for o in outstanding), Decimal('0'))
        adjusted_ledger = ledger_balance + sum((Decimal(str(u['amount'])) for u in unmatched_statement),
                                               Decimal('0'))
    return jsonify({
        'bank_account': {'id': bank.id, 'name': bank.name, 'currency_code': bank.currency.code},
        'as_of_date': as_of.isoformat(),
        'ledger_balance': float(ledger_balance),
        'statement': _serialize_statement(statement, with_lines=False) if statement else None,
        'statement_balance': float(statement_balance) if statement_balance is not None else None,
        'outstanding_ledger_items': outstanding,
        'unmatched_statement_lines': unmatched_statement,
        'adjusted_statement_balance': float(adjusted_statement) if adjusted_statement is not None else None,
        'adjusted_ledger_balance': float(adjusted_ledger) if adjusted_ledger is not None else None,
        'difference': (float(adjusted_statement - adjusted_ledger) if adjusted_statement is not None else None),
        'reconciled': adjusted_statement is not None and adjusted_statement == adjusted_ledger,
    })


# --------------------------------------------------------------------------- staff advances
def _advance_account():
    settings = posting.organization_settings()
    code = settings.advance_account_code if settings else '1130'
    account = posting.account_by_code(code)
    if account is None or account.account_type != AccountType.ASSET:
        raise PostingError(f'Advances account {code} is missing or is not an asset; '
                           'set advance_account_code in the organization settings', 409)
    return account


def _advance_open(advance):
    return posting.money(advance.amount) - posting.money(advance.settled_amount) - posting.money(advance.refunded_amount)


def _serialize_advance(advance):
    entries = JournalEntry.query.filter(JournalEntry.reference_number.like(f'ADV:{advance.advance_number}%')) \
        .order_by(JournalEntry.entry_date, JournalEntry.id).all()
    return {
        'id': advance.id, 'advance_number': advance.advance_number, 'employee_name': advance.employee_name,
        'user_id': advance.user_id, 'purpose': advance.purpose, 'amount': float(advance.amount),
        'request_date': advance.request_date.isoformat(), 'bank_account_id': advance.bank_account_id,
        'bank_account_name': advance.bank_account.name, 'currency_code': advance.bank_account.currency.code,
        'project_id': advance.project_id, 'status': advance.status,
        'settled_amount': float(advance.settled_amount), 'refunded_amount': float(advance.refunded_amount),
        'open_amount': float(_advance_open(advance)) if advance.status != 'draft' else float(advance.amount),
        'created_by': advance.created_by, 'approved_by': advance.approved_by,
        'issued_at': advance.issued_at.isoformat() if advance.issued_at else None,
        'attachments': attachment_service.count('advance', advance.id),
        'entries': [{'id': e.id, 'entry_number': e.entry_number, 'entry_date': e.entry_date.isoformat(),
                     'reference_number': e.reference_number, 'description': e.description} for e in entries],
    }


@treasury_bp.route('/advances', methods=['GET'])
@check_permission('advance_read')
def list_advances():
    query = StaffAdvance.query
    if request.args.get('status'):
        query = query.filter(StaffAdvance.status == request.args['status'])
    advances = query.order_by(StaffAdvance.request_date.desc(), StaffAdvance.id.desc()).all()
    return jsonify({'advances': [_serialize_advance(a) for a in advances]})


@treasury_bp.route('/advances', methods=['POST'])
@check_permission('advance_create')
def create_advance():
    data = request.get_json(silent=True) or {}
    try:
        if not (data.get('employee_name') or '').strip() or not (data.get('purpose') or '').strip():
            raise PostingError('employee_name and purpose are required')
        amount = _money(data.get('amount'), 'amount')
        if amount <= 0:
            raise PostingError('amount must be positive')
        request_date = _date(data.get('request_date') or date.today().isoformat(), 'request_date')
        bank = _bank(data.get('bank_account_id'))
        project_id = _id(data.get('project_id'), 'project_id')
        if project_id is not None and not db.session.get(Project, project_id):
            raise PostingError('project not found')
    except PostingError as error:
        return _failed(error)
    advance = StaffAdvance(
        advance_number=next_number(StaffAdvance.advance_number, f"ADV{request_date.strftime('%Y%m')}", 4),
        employee_name=data['employee_name'].strip(), user_id=_id(data.get('user_id'), 'user_id'),
        purpose=data['purpose'].strip(), amount=amount, request_date=request_date, bank_account_id=bank.id,
        project_id=project_id, status='draft', created_by=g.current_user.id)
    db.session.add(advance)
    db.session.flush()
    log_audit_trail('staff_advances', advance.id, 'INSERT', new_values={
        'advance_number': advance.advance_number, 'amount': str(amount)}, commit=False)
    db.session.commit()
    return jsonify(_serialize_advance(advance)), 201


@treasury_bp.route('/advances/<int:advance_id>', methods=['GET'])
@check_permission('advance_read')
def get_advance(advance_id):
    return jsonify(_serialize_advance(StaffAdvance.query.get_or_404(advance_id)))


@treasury_bp.route('/advances/<int:advance_id>/approve', methods=['POST'])
@check_permission('advance_approve')
def approve_advance(advance_id):
    """Approve and pay out: Dr advances, Cr bank."""
    advance = StaffAdvance.query.get_or_404(advance_id)
    data = request.get_json(silent=True) or {}
    try:
        if advance.status != 'draft':
            raise PostingError(f'Only draft advances can be approved; this advance is {advance.status}', 409)
        posting.check_reviewer_id(advance.created_by, g.current_user, 'approve', 'advance')
        issue_date = _date(data['issue_date'], 'issue_date') if data.get('issue_date') else advance.request_date
        currency = advance.bank_account.currency
        rate = _rate(currency, issue_date, data.get('exchange_rate'))
        approval_service.authorize('advance', posting.money(advance.amount * rate), g.current_user,
                                   'staff_advances', advance.id,
                                   org_unit_id=approval_service.document_unit([advance.project_id]),
                                   preparer_id=advance.created_by)
        attachment_service.require('advance', advance.id, advance.amount * rate)
        receivable = _advance_account()
        entry = posting.create_system_entry(
            issue_date, f'Advance {advance.advance_number} to {advance.employee_name}: {advance.purpose}',
            [{'account_id': receivable.id, 'debit_amount': advance.amount, 'credit_amount': 0,
              'project_id': advance.project_id, 'description': f'Advance {advance.employee_name}'},
             {'account_id': advance.bank_account.account_id, 'debit_amount': 0, 'credit_amount': advance.amount,
              'description': f'Advance {advance.advance_number}'}],
            g.current_user, source='advance', reference_number=f'ADV:{advance.advance_number}:ISSUE',
            currency=currency, exchange_rate=rate, commit=False)
    except PostingError as error:
        return _failed(error)
    advance.status = 'issued'
    advance.issue_entry_id = entry.id
    advance.approved_by = g.current_user.id
    advance.issued_at = datetime.utcnow()
    log_audit_trail('staff_advances', advance.id, 'ISSUE', new_values={'entry': entry.entry_number}, commit=False)
    db.session.commit()
    return jsonify(_serialize_advance(advance))


def _advance_movement(advance, kind):
    data = request.get_json(silent=True) or {}
    if advance.status not in ('issued', 'partially_settled'):
        raise PostingError(f'The advance is {advance.status}; only issued advances can be settled or refunded', 409)
    on_date = _date(data.get('date') or date.today().isoformat(), 'date')
    currency = advance.bank_account.currency
    rate = Decimal(str(advance.issue_entry.exchange_rate)) if advance.issue_entry else Decimal('1')
    receivable = _advance_account()
    warnings = []
    if kind == 'settle':
        rows = _lines(data.get('lines'), on_date, exclude_account_id=receivable.id)
        total = sum((r['amount'] for r in rows), Decimal('0'))
        if total > _advance_open(advance):
            raise PostingError(f'Expenses exceed the open advance ({_advance_open(advance)})')
        warnings = budget_control.check_spending(_budget_items(rows, rate))
        lines = [_gl_line(r, 'debit') for r in rows] + [
            {'account_id': receivable.id, 'debit_amount': 0, 'credit_amount': total,
             'description': f'Settlement {advance.advance_number}'}]
        description = f'Settlement of advance {advance.advance_number} ({advance.employee_name})'
    else:
        total = _money(data.get('amount'), 'amount')
        if total <= 0 or total > _advance_open(advance):
            raise PostingError(f'Refund must be positive and at most the open advance ({_advance_open(advance)})')
        lines = [{'account_id': advance.bank_account.account_id, 'debit_amount': total, 'credit_amount': 0,
                  'description': f'Refund {advance.advance_number}'},
                 {'account_id': receivable.id, 'debit_amount': 0, 'credit_amount': total,
                  'description': f'Refund {advance.advance_number}'}]
        description = f'Refund of advance {advance.advance_number} ({advance.employee_name})'
    count = JournalEntry.query.filter(JournalEntry.reference_number.like(f'ADV:{advance.advance_number}:%')).count()
    entry = posting.create_system_entry(
        on_date, description, lines, g.current_user, source='advance',
        reference_number=f'ADV:{advance.advance_number}:{kind.upper()}{count}', currency=currency,
        exchange_rate=rate, commit=False)
    if kind == 'settle':
        advance.settled_amount = posting.money(advance.settled_amount) + total
    else:
        advance.refunded_amount = posting.money(advance.refunded_amount) + total
    advance.status = 'settled' if _advance_open(advance) == 0 else 'partially_settled'
    log_audit_trail('staff_advances', advance.id, kind.upper(),
                    new_values={'amount': str(total), 'entry': entry.entry_number, 'status': advance.status},
                    commit=False)
    return warnings


@treasury_bp.route('/advances/<int:advance_id>/settle', methods=['POST'])
@check_permission('advance_create')
def settle_advance(advance_id):
    """Account for spending: body {date, lines:[{account_id, amount, ...dimensions}]}."""
    advance = StaffAdvance.query.get_or_404(advance_id)
    try:
        warnings = _advance_movement(advance, 'settle')
    except PostingError as error:
        return _failed(error)
    db.session.commit()
    body = _serialize_advance(advance)
    body['budget_warnings'] = warnings
    return jsonify(body)


@treasury_bp.route('/advances/<int:advance_id>/refund', methods=['POST'])
@check_permission('advance_create')
def refund_advance(advance_id):
    """Unspent cash returned: body {date, amount}."""
    advance = StaffAdvance.query.get_or_404(advance_id)
    try:
        _advance_movement(advance, 'refund')
    except PostingError as error:
        return _failed(error)
    db.session.commit()
    return jsonify(_serialize_advance(advance))
