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
- Data Entry Clerk   enters journal drafts only.
- Auditor            read-only access to everything, including the audit log.

Note: holding both journal_create and journal_post (Financial Manager) still
lets one person create and post the same entry. Enforcing maker != checker
is planned for Phase 3 (G12).
"""
import json

PERMISSION_GROUPS = {
    'account': ['account_read', 'account_create', 'account_update', 'account_delete'],
    'journal': ['journal_read', 'journal_create', 'journal_update', 'journal_delete', 'journal_post'],
    'cost_center': ['cost_center_read', 'cost_center_create', 'cost_center_update', 'cost_center_delete'],
    'project': ['project_read', 'project_create', 'project_update', 'project_delete'],
    'budget': ['budget_read', 'budget_create', 'budget_update', 'budget_delete', 'budget_approve'],
    'donor': ['donor_read', 'donor_create', 'donor_update', 'donor_delete'],
    'grant': ['grant_read', 'grant_create', 'grant_update', 'grant_delete'],
    'currency': ['currency_read', 'currency_create', 'currency_update'],
    'supplier': ['supplier_read', 'supplier_create', 'supplier_update', 'supplier_delete',
                 'supplier_invoice_create'],
    'purchase_order': ['purchase_order_read', 'purchase_order_create', 'purchase_order_update'],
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
    'journal_create', 'journal_update', 'journal_delete', 'journal_post',
    'cost_center_create', 'cost_center_update', 'cost_center_delete',
    'project_create', 'project_update', 'project_delete',
    'budget_create', 'budget_update', 'budget_delete', 'budget_approve',
    'donor_create', 'donor_update', 'donor_delete',
    'grant_create', 'grant_update', 'grant_delete',
    'currency_create', 'currency_update',
    'supplier_create', 'supplier_update', 'supplier_delete', 'supplier_invoice_create',
    'purchase_order_create', 'purchase_order_update',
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
            'cost_center_read', 'project_read', 'budget_read', 'donor_read', 'grant_read',
            'currency_read', 'supplier_read', 'supplier_invoice_create', 'purchase_order_read',
            'payment_read', 'asset_read', 'reports_read', 'dashboard_read',
        }),
    },
    {
        'name': 'Data Entry Clerk',
        'description': 'Enters journal entry drafts',
        'permissions': sorted({
            'account_read', 'journal_read', 'journal_create', 'journal_update',
            'cost_center_read', 'project_read', 'currency_read', 'dashboard_read',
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
