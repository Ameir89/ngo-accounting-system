# backend/api/reports/financial_data.py
"""Pure builders of the core statements (dicts, no request handling).

build_trial_balance is also used by the exports (api/data_exchange.py and
services/data_exchange_service.py)."""
from sqlalchemy import func
from datetime import datetime
from decimal import Decimal
from models import db, Account, AccountType, JournalEntry, JournalEntryLine
from utils import account_rules
from services.posting_service import base_currency_code


def build_trial_balance(as_of_date):
    """Trial balance as of a date (dict). Shared by the report and the exports."""
    # Sum only lines of POSTED entries dated on/before as_of_date.
    # The posted/date filter must be applied to the lines themselves (inner join
    # inside the subquery); filtering only in the ON clause of a second outer
    # join would still let lines of unposted or future entries through.
    posted_lines = db.session.query(
        JournalEntryLine.account_id.label('account_id'),
        func.sum(JournalEntryLine.base_debit).label('total_debit'),
        func.sum(JournalEntryLine.base_credit).label('total_credit')
    ).join(
        JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(
        JournalEntry.is_posted == True,
        JournalEntry.entry_date <= as_of_date
    ).group_by(JournalEntryLine.account_id).subquery()

    # Inactive accounts are kept: a deactivated account may still carry a balance,
    # and dropping it would unbalance the trial balance.
    query = db.session.query(
        Account.id,
        Account.code,
        Account.name,
        Account.name_ar,
        Account.account_type,
        Account.parent_id,
        Account.level,
        func.coalesce(posted_lines.c.total_debit, 0).label('total_debit'),
        func.coalesce(posted_lines.c.total_credit, 0).label('total_credit')
    ).outerjoin(
        posted_lines, Account.id == posted_lines.c.account_id
    ).order_by(Account.code)
    
    results = query.all()
    
    # Process results and calculate balances
    trial_balance_data = []
    account_type_totals = {}
    total_debit = Decimal('0')
    total_credit = Decimal('0')
    
    for result in results:
        debit_balance = Decimal(str(result.total_debit or 0))
        credit_balance = Decimal(str(result.total_credit or 0))
        net_balance = debit_balance - credit_balance
        
        # Determine normal balance side based on account type
        if result.account_type in [AccountType.ASSET, AccountType.EXPENSE]:
            # Normal debit balance
            if net_balance >= 0:
                debit_amount = net_balance
                credit_amount = Decimal('0')
            else:
                debit_amount = Decimal('0')
                credit_amount = abs(net_balance)
        else:
            # Normal credit balance (LIABILITY, EQUITY, REVENUE)
            if net_balance <= 0:
                credit_amount = abs(net_balance)
                debit_amount = Decimal('0')
            else:
                debit_amount = net_balance
                credit_amount = Decimal('0')
        
        # Only include accounts with non-zero balances
        if debit_amount != 0 or credit_amount != 0:
            account_data = {
                'account_id': result.id,
                'account_code': result.code,
                'account_name': result.name,
                'account_name_ar': result.name_ar,
                'account_type': result.account_type.value,
                'parent_id': result.parent_id,
                'level': result.level,
                'debit_amount': float(debit_amount),
                'credit_amount': float(credit_amount),
                'net_balance': float(net_balance)
            }
            trial_balance_data.append(account_data)
            
            # Update totals
            total_debit += debit_amount
            total_credit += credit_amount
            
            # Update account type totals
            acc_type = result.account_type.value
            if acc_type not in account_type_totals:
                account_type_totals[acc_type] = {'debit': Decimal('0'), 'credit': Decimal('0')}
            account_type_totals[acc_type]['debit'] += debit_amount
            account_type_totals[acc_type]['credit'] += credit_amount
    
    # Calculate variance (should be zero in a balanced system)
    variance = total_debit - total_credit
    is_balanced = abs(variance) < Decimal('0.01')
    
    # Organize by account types
    accounts_by_type = {}
    for account in trial_balance_data:
        acc_type = account['account_type']
        if acc_type not in accounts_by_type:
            accounts_by_type[acc_type] = []
        accounts_by_type[acc_type].append(account)
    
    response_data = {
        'report_info': {
            'report_name': 'Trial Balance',
            'as_of_date': as_of_date.isoformat(),
            'generated_at': datetime.utcnow().isoformat(),
            'currency': base_currency_code()
        },
        'summary': {
            'total_debit': float(total_debit),
            'total_credit': float(total_credit),
            'variance': float(variance),
            'is_balanced': is_balanced,
            'accounts_count': len(trial_balance_data)
        },
        'accounts_by_type': accounts_by_type,
        'all_accounts': trial_balance_data,
        'account_type_totals': {
            acc_type: {
                'debit': float(totals['debit']),
                'credit': float(totals['credit'])
            }
            for acc_type, totals in account_type_totals.items()
        }
    }
    return response_data

def _account_sums(*filters):
    """{account_id: SUM(base_debit - base_credit)} over posted lines matching filters."""
    rows = db.session.query(
        JournalEntryLine.account_id,
        func.sum(JournalEntryLine.base_debit - JournalEntryLine.base_credit).label('balance')
    ).join(
        JournalEntry, JournalEntryLine.journal_entry_id == JournalEntry.id
    ).filter(
        JournalEntry.is_posted == True, *filters
    ).group_by(JournalEntryLine.account_id).all()
    return {row.account_id: Decimal(str(row.balance or 0)) for row in rows}


def _accounts_by_id(ids):
    if not ids:
        return {}
    return {a.id: a for a in Account.query.filter(Account.id.in_(list(ids))).all()}


def _line_item(account, amount):
    return {
        'account_id': account.id,
        'account_code': account.code,
        'account_name': account.name,
        'account_name_ar': account.name_ar,
        'level': account.level,
        'classification': account_rules.statement_classification(account),
        'is_contra': bool(account.is_contra),
        'balance': float(amount),
    }


def build_balance_sheet(as_of_date):
    """Statement of financial position as of a date (G03).

    * Balances are signed in the direction of their section: a contra asset
      (accumulated depreciation) is negative and reduces total assets; an
      overdrawn bank account is a negative asset. Nothing is made positive
      with abs().
    * Revenue and expense not yet closed to net assets (the current year, or
      any year before its year-end close) appear as "Change in net assets",
      so assets = liabilities + net assets always holds for balanced books.
    * Sections come from the account classification (utils.account_rules),
      not from account names.
    """
    sums = _account_sums(JournalEntry.entry_date <= as_of_date)
    accounts = _accounts_by_id(sums.keys())

    data = {
        'assets': {'current_assets': [], 'non_current_assets': [], 'total_assets': Decimal('0')},
        'liabilities': {'current_liabilities': [], 'non_current_liabilities': [],
                        'total_liabilities': Decimal('0')},
        'equity': {'equity_items': [], 'unrestricted': Decimal('0'), 'restricted': Decimal('0'),
                   'change_in_net_assets': Decimal('0'), 'total_equity': Decimal('0')},
    }
    for account_id, debit_minus_credit in sorted(sums.items(), key=lambda kv: accounts[kv[0]].code):
        account = accounts[account_id]
        if account.account_type in (AccountType.REVENUE, AccountType.EXPENSE):
            data['equity']['change_in_net_assets'] -= debit_minus_credit
            continue
        if debit_minus_credit == 0:
            continue
        amount = account_rules.signed_balance(account, debit_minus_credit)
        classification = account_rules.statement_classification(account)
        item = _line_item(account, amount)
        if classification == 'current_asset':
            data['assets']['current_assets'].append(item)
            data['assets']['total_assets'] += amount
        elif classification == 'non_current_asset':
            data['assets']['non_current_assets'].append(item)
            data['assets']['total_assets'] += amount
        elif classification == 'current_liability':
            data['liabilities']['current_liabilities'].append(item)
            data['liabilities']['total_liabilities'] += amount
        elif classification == 'non_current_liability':
            data['liabilities']['non_current_liabilities'].append(item)
            data['liabilities']['total_liabilities'] += amount
        else:
            data['equity']['equity_items'].append(item)
            key = 'restricted' if classification == 'net_assets_restricted' else 'unrestricted'
            data['equity'][key] += amount
            data['equity']['total_equity'] += amount

    change = data['equity']['change_in_net_assets']
    if change != 0:
        data['equity']['equity_items'].append({
            'account_id': None, 'account_code': None,
            'account_name': 'Change in net assets (not yet closed)',
            'account_name_ar': 'التغير في صافي الأصول (غير مقفل)',
            'level': 1, 'classification': 'net_assets_unrestricted', 'is_contra': False,
            'balance': float(change),
        })
        data['equity']['unrestricted'] += change
        data['equity']['total_equity'] += change

    for section, keys in (('assets', ['total_assets']), ('liabilities', ['total_liabilities']),
                          ('equity', ['unrestricted', 'restricted', 'change_in_net_assets', 'total_equity'])):
        for key in keys:
            data[section][key] = float(data[section][key])
    return data


REVENUE_CATEGORIES = (
    ('grants', ('grant',)),
    ('donations', ('donation', 'contribution')),
    ('service_revenue', ('service', 'program')),
)


def build_income_statement(period_start, period_end):
    """Statement of activities for a period (G03).

    Year-end closing entries are excluded: they move the result to net assets
    and would otherwise zero the year. Expenses are grouped by the functional
    class of their account (program / management & general / fundraising).
    """
    sums = _account_sums(JournalEntry.entry_date >= period_start,
                         JournalEntry.entry_date <= period_end,
                         JournalEntry.source != 'closing')
    accounts = _accounts_by_id(sums.keys())

    revenues, expenses = [], []
    total_revenue = total_expenses = Decimal('0')
    revenue_by_category = {'grants': Decimal('0'), 'donations': Decimal('0'),
                           'service_revenue': Decimal('0'), 'other': Decimal('0')}
    by_function = {'program_services': Decimal('0'), 'management_general': Decimal('0'),
                   'fundraising': Decimal('0')}
    function_key = {'program': 'program_services', 'management_general': 'management_general',
                    'fundraising': 'fundraising'}

    for account_id, debit_minus_credit in sorted(sums.items(), key=lambda kv: accounts[kv[0]].code):
        account = accounts[account_id]
        if debit_minus_credit == 0:
            continue
        if account.account_type == AccountType.REVENUE:
            amount = -debit_minus_credit
            total_revenue += amount
            name = (account.name or '').lower()
            category = next((key for key, words in REVENUE_CATEGORIES if any(w in name for w in words)), 'other')
            revenue_by_category[category] += amount
            item = _line_item(account, amount)
            item['amount'] = item.pop('balance')
            item['category'] = category
            revenues.append(item)
        elif account.account_type == AccountType.EXPENSE:
            amount = debit_minus_credit
            total_expenses += amount
            functional = account_rules.functional_class(account)
            by_function[function_key[functional]] += amount
            item = _line_item(account, amount)
            item['amount'] = item.pop('balance')
            item['functional_class'] = functional
            expenses.append(item)

    return {
        'revenues': {
            'by_account': revenues,
            'by_category': {k: float(v) for k, v in revenue_by_category.items()},
            'total_revenue': float(total_revenue)
        },
        'expenses': {
            'by_account': expenses,
            'by_function': {k: float(v) for k, v in by_function.items()},
            'total_expenses': float(total_expenses)
        },
        'net_income': float(total_revenue - total_expenses)
    }
