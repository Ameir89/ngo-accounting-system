# backend/services/parallel_run_service.py
"""Parallel run (Phase 6): reconcile the legacy system's trial balance with
this system's, account by account, for a period end.

During the parallel run the same month is kept in both systems. At period end
the finance team exports the legacy trial balance (CSV or Excel) and uploads it
here. The comparison:

* reads one row per legacy account: a code column and either debit/credit
  columns or a single signed balance column (debit positive). Amounts like
  "1,234.50" and "(100.00)" are understood;
* optionally maps legacy account codes to this system's codes (a second file
  with legacy_code,system_code; several legacy codes may map to one account,
  and are then added together);
* compares the net balance (debit - credit) of every account as of the date,
  from POSTED entries only (the same rule as the trial balance report), each
  account on its own lines (no roll-up into parent accounts);
* classifies each account as matched, different, missing_in_system or
  missing_in_legacy, with a tolerance for rounding (default 0.01).

The result (JSON, or an Excel workbook with a sign-off sheet) is the evidence
for the parallel-run checklist in docs/parallel-run.md.
"""
import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func

from models import Account, JournalEntry, JournalEntryLine, db

CODE_COLUMNS = ('account_code', 'code', 'account', 'account_no', 'account_number', 'رمز الحساب', 'رقم الحساب')
NAME_COLUMNS = ('account_name', 'name', 'description', 'اسم الحساب')
DEBIT_COLUMNS = ('debit', 'dr', 'debit_balance', 'مدين')
CREDIT_COLUMNS = ('credit', 'cr', 'credit_balance', 'دائن')
BALANCE_COLUMNS = ('balance', 'net', 'net_balance', 'closing_balance', 'الرصيد')
MAX_ROWS = 20000
CENT = Decimal('0.01')


class ParallelRunError(ValueError):
    """The uploaded file cannot be compared; the message says why."""


def _normalise(header):
    return re.sub(r'[\s\-]+', '_', str(header or '').strip().lower())


def parse_amount(value):
    """'1,234.50' -> 1234.50, '(100)' -> -100, '' -> 0. Raises ParallelRunError."""
    if value is None:
        return Decimal('0')
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).strip().replace(',', '').replace('٬', '').replace(' ', '')
    if text in ('', '-'):
        return Decimal('0')
    negative = text.startswith('(') and text.endswith(')')
    text = text.strip('()')
    if text.endswith('-'):  # "100-" (some legacy exports)
        negative, text = True, text[:-1]
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ParallelRunError(f'Not an amount: {value!r}')
    return -amount if negative else amount


def read_rows(content, filename):
    """Rows of a CSV or Excel file as dicts with normalised headers."""
    name = (filename or '').lower()
    if name.endswith(('.xlsx', '.xlsm')):
        from openpyxl import load_workbook
        try:
            sheet = load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
        except Exception:
            raise ParallelRunError('The Excel file cannot be read')
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            return []
        headers = [_normalise(h) for h in values[0]]
        rows = [dict(zip(headers, row)) for row in values[1:] if any(cell not in (None, '') for cell in row)]
    elif name.endswith('.csv'):
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = content.decode('cp1256')  # Arabic Windows exports
        reader = csv.DictReader(io.StringIO(text))
        reader.fieldnames = [_normalise(h) for h in (reader.fieldnames or [])]
        rows = [row for row in reader if any((v or '').strip() for v in row.values() if isinstance(v, str))]
    else:
        raise ParallelRunError('Upload a .csv or .xlsx file')
    if len(rows) > MAX_ROWS:
        raise ParallelRunError(f'Too many rows ({len(rows)}); the limit is {MAX_ROWS}')
    return rows


def _pick(headers, candidates):
    return next((c for c in (_normalise(c) for c in candidates) if c in headers), None)


def parse_legacy_trial_balance(content, filename):
    """{legacy_code: {'name', 'balance'}}; balance = debit - credit."""
    rows = read_rows(content, filename)
    if not rows:
        raise ParallelRunError('The legacy trial balance is empty')
    headers = set(rows[0])
    code_col = _pick(headers, CODE_COLUMNS)
    if not code_col:
        raise ParallelRunError('No account code column (expected one of: account_code, code, account)')
    name_col = _pick(headers, NAME_COLUMNS)
    debit_col, credit_col = _pick(headers, DEBIT_COLUMNS), _pick(headers, CREDIT_COLUMNS)
    balance_col = _pick(headers, BALANCE_COLUMNS)
    if not ((debit_col and credit_col) or balance_col):
        raise ParallelRunError('Expected debit and credit columns, or a balance column')

    accounts = {}
    for number, row in enumerate(rows, start=2):
        code = str(row.get(code_col) or '').strip()
        if code.endswith('.0') and code[:-2].isdigit():  # Excel turned the code into a number
            code = code[:-2]
        if not code or code.lower() in ('total', 'totals', 'الإجمالي', 'المجموع'):
            continue
        try:
            if debit_col and credit_col:
                balance = parse_amount(row.get(debit_col)) - parse_amount(row.get(credit_col))
            else:
                balance = parse_amount(row.get(balance_col))
        except ParallelRunError as error:
            raise ParallelRunError(f'Row {number} ({code}): {error}')
        entry = accounts.setdefault(code, {'name': '', 'balance': Decimal('0')})
        entry['balance'] += balance
        if name_col and not entry['name']:
            entry['name'] = str(row.get(name_col) or '').strip()
    return accounts


def parse_mapping(content, filename):
    """{legacy_code: system_code} from a file with legacy_code and system_code columns."""
    rows = read_rows(content, filename)
    headers = set(rows[0]) if rows else set()
    legacy_col = _pick(headers, ('legacy_code', 'old_code', 'legacy_account'))
    system_col = _pick(headers, ('system_code', 'new_code', 'account_code'))
    if not (legacy_col and system_col):
        raise ParallelRunError('The mapping file needs legacy_code and system_code columns')
    mapping = {}
    for row in rows:
        legacy, system = str(row.get(legacy_col) or '').strip(), str(row.get(system_col) or '').strip()
        if legacy and system:
            mapping[legacy] = system
    return mapping


def system_balances(as_of_date):
    """{code: {'name', 'balance'}} from posted entries dated on or before as_of_date."""
    totals = dict(db.session.query(
        JournalEntryLine.account_id,
        func.coalesce(func.sum(JournalEntryLine.base_debit), 0) - func.coalesce(func.sum(JournalEntryLine.base_credit), 0),
    ).join(JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id).filter(
        JournalEntry.is_posted.is_(True), JournalEntry.entry_date <= as_of_date,
    ).group_by(JournalEntryLine.account_id).all())
    return {account.code: {'name': account.name, 'balance': Decimal(str(totals.get(account.id, 0)))}
            for account in Account.query.order_by(Account.code).all()}


def compare(legacy, system, mapping=None, tolerance=CENT, as_of_date=None):
    """The reconciliation: summary and one row per account."""
    mapping = mapping or {}
    mapped = {}
    sources = {}
    for legacy_code, entry in legacy.items():
        code = mapping.get(legacy_code, legacy_code)
        target = mapped.setdefault(code, {'name': entry['name'], 'balance': Decimal('0')})
        target['balance'] += entry['balance']
        sources.setdefault(code, []).append(legacy_code)

    rows = []
    for code in sorted(set(mapped) | {c for c, e in system.items() if e['balance'] != 0}):
        legacy_entry, system_entry = mapped.get(code), system.get(code)
        legacy_balance = legacy_entry['balance'] if legacy_entry else Decimal('0')
        system_balance = system_entry['balance'] if system_entry else Decimal('0')
        difference = system_balance - legacy_balance
        if system_entry is None:
            status = 'missing_in_system'
        elif legacy_entry is None:
            status = 'missing_in_legacy'
        elif abs(difference) <= tolerance:
            status = 'matched'
        else:
            status = 'different'
        rows.append({
            'account_code': code,
            'account_name': (system_entry or legacy_entry)['name'],
            'legacy_codes': sources.get(code, []),
            'legacy_balance': str(legacy_balance.quantize(CENT)),
            'system_balance': str(system_balance.quantize(CENT)),
            'difference': str(difference.quantize(CENT)),
            'status': status,
        })

    counts = {status: sum(1 for r in rows if r['status'] == status)
              for status in ('matched', 'different', 'missing_in_system', 'missing_in_legacy')}
    legacy_net = sum((e['balance'] for e in legacy.values()), Decimal('0'))
    system_net = sum((e['balance'] for e in system.values()), Decimal('0'))
    summary = {
        'as_of_date': as_of_date.isoformat() if isinstance(as_of_date, date) else as_of_date,
        'tolerance': str(tolerance),
        'accounts_compared': len(rows),
        **counts,
        # Both trial balances should balance on their own (net 0)
        'legacy_net': str(legacy_net.quantize(CENT)),
        'system_net': str(system_net.quantize(CENT)),
        'total_absolute_difference': str(sum((abs(Decimal(r['difference'])) for r in rows), Decimal('0')).quantize(CENT)),
        'ok': counts['matched'] == len(rows) and abs(legacy_net) <= tolerance and abs(system_net) <= tolerance,
    }
    return {'summary': summary, 'rows': rows}


def reconcile(as_of_date, legacy_content, legacy_filename, mapping_content=None, mapping_filename=None,
              tolerance=CENT):
    legacy = parse_legacy_trial_balance(legacy_content, legacy_filename)
    mapping = parse_mapping(mapping_content, mapping_filename) if mapping_content else {}
    return compare(legacy, system_balances(as_of_date), mapping, tolerance, as_of_date)


def to_excel(result, prepared_by=''):
    """Workbook: Summary, Reconciliation (every account) and a sign-off block."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = 'Summary'
    summary = result['summary']
    summary_sheet.append(['Parallel run reconciliation'])
    summary_sheet['A1'].font = Font(bold=True, size=14)
    for key in ('as_of_date', 'accounts_compared', 'matched', 'different', 'missing_in_system',
                'missing_in_legacy', 'legacy_net', 'system_net', 'total_absolute_difference', 'tolerance'):
        summary_sheet.append([key.replace('_', ' ').capitalize(), summary[key]])
    summary_sheet.append(['Result', 'RECONCILED' if summary['ok'] else 'DIFFERENCES TO EXPLAIN'])
    summary_sheet.append([])
    summary_sheet.append(['Sign-off', 'Name', 'Signature', 'Date'])
    for role in ('Prepared by (accountant)', 'Reviewed by (finance manager)', 'Internal auditor'):
        summary_sheet.append([role, prepared_by if role.startswith('Prepared') else '', '', ''])
    summary_sheet.column_dimensions['A'].width = 34
    summary_sheet.column_dimensions['B'].width = 24

    sheet = workbook.create_sheet('Reconciliation')
    headers = ['Account code', 'Account name', 'Legacy code(s)', 'Legacy balance', 'System balance',
               'Difference', 'Status', 'Explanation']
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    highlight = PatternFill('solid', fgColor='FFF2CC')
    for row in result['rows']:
        sheet.append([row['account_code'], row['account_name'], ', '.join(row['legacy_codes']),
                      float(row['legacy_balance']), float(row['system_balance']), float(row['difference']),
                      row['status'], ''])
        if row['status'] != 'matched':
            for cell in sheet[sheet.max_row]:
                cell.fill = highlight
    for column, width in zip('ABCDEFGH', (14, 34, 16, 16, 16, 14, 18, 40)):
        sheet.column_dimensions[column].width = width
    for column in 'DEF':
        for cell in sheet[column][1:]:
            cell.number_format = '#,##0.00;(#,##0.00)'
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer
