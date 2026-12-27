# backend/utils/permissions.py
"""Single source of truth for permissions and the default roles.

Every permission checked with @check_permission must appear in
ALL_PERMISSIONS (a test enforces this). Default roles follow least
privilege:

- Administrator      everything ('*'), including users and system settings.
- Financial Manager  runs finance end to end: posts and reverses entries,
                     manages and approves budgets (not one they submitted), grants, donors, suppliers, payments
                     and assets. No user or system administration.
- Accountant         prepares transactions (journal drafts, supplier
                     invoices) and reads what is needed for that. Cannot
                     post: a Financial Manager reviews and posts.
- Program Manager    runs projects (work plan, MEL), raises and approves
                     purchase requisitions, records goods receipts.
- Procurement Officer runs quotations and purchase orders and receives goods.
- Data Entry Clerk   enters journal drafts only.
- Auditor            read-only access to everything, including the audit log.

Holding both journal_create and journal_post (Financial Manager) does not let
one person prepare and post the same entry: the posting service refuses it
while segregation of duties is on in the organization settings (G12).
"""
import json

PERMISSION_GROUPS = {
    'account': ['account_read', 'account_create', 'account_update', 'account_delete'],
    'journal': ['journal_read', 'journal_create', 'journal_update', 'journal_delete', 'journal_approve',
                'journal_post'],
    'period': ['period_read', 'period_manage', 'year_end_close'],
    'fx': ['fx_revaluation'],
    'treasury': ['bank_account_read', 'bank_account_manage', 'bank_reconcile', 'voucher_read', 'voucher_create',
                 'voucher_approve', 'advance_read', 'advance_create', 'advance_approve'],
    'attachment': ['attachment_read', 'attachment_upload', 'attachment_delete'],
    'cost_center': ['cost_center_read', 'cost_center_create', 'cost_center_update', 'cost_center_delete'],
    'project': ['project_read', 'project_create', 'project_update', 'project_delete', 'project_close',
                'mel_update'],
    'budget': ['budget_read', 'budget_create', 'budget_update', 'budget_delete', 'budget_approve'],
    'donor': ['donor_read', 'donor_create', 'donor_update', 'donor_delete'],
    'grant': ['grant_read', 'grant_create', 'grant_update', 'grant_delete', 'grant_receive', 'grant_closeout'],
    'currency': ['currency_read', 'currency_create', 'currency_update'],
    'supplier': ['supplier_read', 'supplier_create', 'supplier_update', 'supplier_delete',
                 'supplier_invoice_create', 'supplier_invoice_approve'],
    'purchase_order': ['purchase_order_read', 'purchase_order_create', 'purchase_order_update'],
    'procurement': ['requisition_read', 'requisition_create', 'requisition_approve', 'rfq_manage',
                    'goods_receipt_create', 'procurement_policy_manage'],
    'governance': ['org_unit_read', 'org_unit_manage', 'approval_rule_read', 'approval_rule_manage',
                   'delegation_manage'],
    'payment': ['payment_read', 'payment_create'],
    'asset': ['asset_read', 'asset_create', 'asset_update', 'asset_delete'],
    'reporting': ['reports_read', 'dashboard_read'],
    'audit': ['audit_read'],
    'organization': ['organization_read', 'organization_update'],
    'data': ['data_import'],
    'users': ['user_read', 'user_create', 'user_update', 'user_admin'],
    'system': ['system_admin'],
}

ALL_PERMISSIONS = sorted({p for group in PERMISSION_GROUPS.values() for p in group})

READ_PERMISSIONS = sorted(p for p in ALL_PERMISSIONS if p.endswith('_read'))

_FINANCE_WRITE = [
    'account_create', 'account_update', 'account_delete',
    'journal_create', 'journal_update', 'journal_delete', 'journal_approve', 'journal_post',
    'period_manage', 'year_end_close', 'fx_revaluation',
    'bank_account_manage', 'bank_reconcile', 'voucher_create', 'voucher_approve',
    'advance_create', 'advance_approve', 'attachment_upload', 'attachment_delete',
    'supplier_invoice_approve',
    'cost_center_create', 'cost_center_update', 'cost_center_delete',
    'project_create', 'project_update', 'project_delete', 'project_close', 'mel_update',
    'budget_create', 'budget_update', 'budget_delete', 'budget_approve',
    'donor_create', 'donor_update', 'donor_delete',
    'grant_create', 'grant_update', 'grant_delete', 'grant_receive', 'grant_closeout',
    'currency_create', 'currency_update',
    'supplier_create', 'supplier_update', 'supplier_delete', 'supplier_invoice_create',
    'purchase_order_create', 'purchase_order_update',
    'requisition_create', 'requisition_approve', 'rfq_manage', 'goods_receipt_create', 'procurement_policy_manage',
    'delegation_manage',
    'payment_create',
    'asset_create', 'asset_update', 'asset_delete',
    'data_import',
]

DEFAULT_ROLES = [
    {
        'name': 'Administrator',
        'description': 'Full system access',
        'permissions': ['*'],
    },
    {
        'name': 'Financial Manager',
        'description': 'Financial management, posting and reporting',
        'permissions': sorted(set(READ_PERMISSIONS) - {'user_read'} | set(_FINANCE_WRITE)),
    },
    {
        'name': 'Accountant',
        'description': 'Prepares accounting transactions (cannot post)',
        'permissions': sorted({
            'account_read', 'journal_read', 'journal_create', 'journal_update', 'journal_delete',
            'period_read', 'cost_center_read', 'project_read', 'budget_read', 'donor_read', 'grant_read',
            'currency_read', 'supplier_read', 'supplier_invoice_create', 'purchase_order_read',
            'payment_read', 'asset_read', 'reports_read', 'dashboard_read',
            'bank_account_read', 'voucher_read', 'voucher_create', 'advance_read', 'advance_create',
            'attachment_read', 'attachment_upload',
            'requisition_read', 'requisition_create', 'org_unit_read',
        }),
    },
    {
        'name': 'Program Manager',
        'description': 'Runs projects: work plan, MEL, purchase requisitions and goods receipts',
        'permissions': sorted({
            'project_read', 'project_update', 'mel_update', 'grant_read', 'donor_read', 'budget_read',
            'account_read', 'cost_center_read', 'currency_read', 'reports_read', 'dashboard_read',
            'requisition_read', 'requisition_create', 'requisition_approve', 'purchase_order_read',
            'goods_receipt_create', 'supplier_read', 'org_unit_read', 'delegation_manage',
            'attachment_read', 'attachment_upload',
        }),
    },
    {
        'name': 'Procurement Officer',
        'description': 'Runs quotations, purchase orders and goods receipts',
        'permissions': sorted({
            'supplier_read', 'supplier_create', 'supplier_update', 'requisition_read', 'rfq_manage',
            'purchase_order_read', 'purchase_order_create', 'goods_receipt_create', 'project_read',
            'account_read', 'currency_read', 'donor_read', 'grant_read', 'budget_read', 'dashboard_read',
            'org_unit_read', 'attachment_read', 'attachment_upload',
        }),
    },
    {
        'name': 'Data Entry Clerk',
        'description': 'Enters journal entry drafts',
        'permissions': sorted({
            'account_read', 'journal_read', 'journal_create', 'journal_update',
            'cost_center_read', 'project_read', 'currency_read', 'dashboard_read',
            'attachment_read', 'attachment_upload',
        }),
    },
    {
        'name': 'Auditor',
        'description': 'Read-only access to all records, reports and the audit log',
        'permissions': READ_PERMISSIONS,
    },
]


def role_permissions_json(role_definition):
    return json.dumps(role_definition['permissions'])


# Privilege boundaries (Phase 7). Whoever manages users and roles may only hand
# out, or act on accounts holding, permissions they hold themselves: a
# user_admin who is not a full administrator cannot create or edit an
# Administrator, give anyone '*', or take over a stronger account by resetting
# its password, e-mail or 2FA.

FULL_ACCESS = '*'


def role_permission_set(role):
    """The permissions of a Role (an empty set when the JSON is broken)."""
    if role is None:
        return set()
    try:
        value = json.loads(role.permissions or '[]')
    except (TypeError, ValueError):
        return set()
    return {p for p in value if isinstance(p, str)} if isinstance(value, list) else set()


def user_permission_set(user):
    return role_permission_set(user.role) if user is not None else set()


def unknown_permissions(permissions):
    """Entries that are not real permission names (nor '*')."""
    known = set(ALL_PERMISSIONS) | {FULL_ACCESS}
    return sorted({p for p in permissions if not isinstance(p, str) or p not in known}, key=str)


def covers(actor_permissions, permissions):
    """Whether the actor holds every permission in `permissions`."""
    actor_permissions = set(actor_permissions)
    if FULL_ACCESS in actor_permissions:
        return True
    return set(permissions) <= actor_permissions


def missing_for(actor_permissions, permissions):
    """The permissions the actor would hand out without holding them."""
    if FULL_ACCESS in set(actor_permissions):
        return []
    return sorted(set(permissions) - set(actor_permissions))
