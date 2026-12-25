# backend/utils/account_rules.py
"""How an account behaves in the statements (G03).

Each rule reads the value stored on the account first, then the nearest
ancestor that has one, then a default derived from the account type. A chart
of accounts therefore only needs classifications on its header accounts.

normal_balance       'debit' for assets and expenses, 'credit' otherwise;
                     a contra account (is_contra) takes the opposite side.
statement_classification
                     where the account appears in the statements.
functional_class     program / management_general / fundraising (expenses).
"""
from models import AccountType

DEBIT, CREDIT = 'debit', 'credit'

CLASSIFICATIONS = (
    'current_asset', 'non_current_asset',
    'current_liability', 'non_current_liability',
    'net_assets_unrestricted', 'net_assets_restricted',
    'revenue', 'expense',
)
FUNCTIONAL_CLASSES = ('program', 'management_general', 'fundraising')

# Balance sheet section of each classification
SECTION = {
    'current_asset': 'assets', 'non_current_asset': 'assets',
    'current_liability': 'liabilities', 'non_current_liability': 'liabilities',
    'net_assets_unrestricted': 'net_assets', 'net_assets_restricted': 'net_assets',
}


def type_normal_balance(account_type):
    return DEBIT if account_type in (AccountType.ASSET, AccountType.EXPENSE) else CREDIT


def _inherited(account, attribute):
    node, seen = account, set()
    while node is not None and node.id not in seen:
        value = getattr(node, attribute)
        if value:
            return value
        seen.add(node.id)
        node = node.parent
    return None


def normal_balance(account):
    if account.normal_balance in (DEBIT, CREDIT):
        return account.normal_balance
    side = type_normal_balance(account.account_type)
    if account.is_contra:
        side = CREDIT if side == DEBIT else DEBIT
    return side


def default_classification(account):
    code = account.code or ''
    if account.account_type == AccountType.ASSET:
        return 'current_asset' if code.startswith('11') else 'non_current_asset'
    if account.account_type == AccountType.LIABILITY:
        return 'current_liability' if code.startswith('21') else 'non_current_liability'
    if account.account_type == AccountType.EQUITY:
        name = (account.name or '').lower()
        if 'restricted' in name and 'unrestricted' not in name:
            return 'net_assets_restricted'
        return 'net_assets_unrestricted'
    return account.account_type.value  # revenue / expense


def statement_classification(account):
    value = _inherited(account, 'statement_classification')
    if value in CLASSIFICATIONS:
        # A classification must fit the account type (an inherited one always does
        # in a sane chart; this guards against a mis-tagged parent).
        if account.account_type in (AccountType.ASSET, AccountType.LIABILITY, AccountType.EQUITY):
            if SECTION.get(value) == {AccountType.ASSET: 'assets', AccountType.LIABILITY: 'liabilities',
                                      AccountType.EQUITY: 'net_assets'}[account.account_type]:
                return value
        elif value == account.account_type.value:
            return value
    return default_classification(account)


def functional_class(account):
    if account.account_type != AccountType.EXPENSE:
        return None
    value = _inherited(account, 'functional_class')
    return value if value in FUNCTIONAL_CLASSES else 'management_general'


def signed_balance(account, debit_minus_credit):
    """Balance in the direction of the account's statement section.

    Assets are shown debit-positive, liabilities and net assets credit-positive.
    A contra asset (accumulated depreciation) therefore comes out negative and
    reduces total assets; an overdrawn bank account is a negative asset.
    """
    if account.account_type in (AccountType.ASSET, AccountType.EXPENSE):
        return debit_minus_credit
    return -debit_minus_credit
