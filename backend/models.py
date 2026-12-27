# Database models

# backend/models.py
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, date
from sqlalchemy import Column, Integer, String, DateTime, Date,  Boolean, Text, ForeignKey, Enum, Numeric
from sqlalchemy.orm import relationship
from sqlalchemy.ext.hybrid import hybrid_property
import enum
import sqlalchemy as sa

db = SQLAlchemy()

# Enums for various status and type fields
class AccountType(enum.Enum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    EXPENSE = "expense"

class TransactionType(enum.Enum):
    DEBIT = "debit"
    CREDIT = "credit"

class JournalEntryType(enum.Enum):
    MANUAL = "manual"
    AUTOMATED = "automated"

class GrantStatus(enum.Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    COMPLETED = "completed"

class AssetDepreciationMethod(enum.Enum):
    STRAIGHT_LINE = "straight_line"
    DECLINING_BALANCE = "declining_balance"

# User and Role Management
class Role(db.Model):
    __tablename__ = 'roles'
    
    id = Column(Integer, primary_key=True)
    name = Column(String(50), unique=True, nullable=False)
    description = Column(Text)
    permissions = Column(Text)  # JSON string of permissions
    created_at = Column(DateTime, default=datetime.utcnow)
    # Users with this role must turn on two-factor authentication before they
    # can use any permission-protected endpoint.
    require_two_factor = Column(Boolean, nullable=False, default=False, server_default=sa.false())
    
    # Relationships
    users = relationship("User", back_populates="role")

class User(db.Model, UserMixin):
    __tablename__ = 'users'
    
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    email = Column(String(100), unique=True, nullable=False)
    password = Column(String(255), nullable=False)
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    phone = Column(String(20))
    is_active = Column(Boolean, default=True)
    language = Column(String(10), default='en')
    role_id = Column(Integer, ForeignKey('roles.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login = Column(DateTime)
    # Organizational unit and data scope (G25): 'all' sees every unit's data,
    # 'unit' only the data of the user's unit and the units below it
    org_unit_id = Column(Integer, ForeignKey('org_units.id', name='fk_user_org_unit', use_alter=True))
    data_scope = Column(String(10), nullable=False, default='all', server_default='all')
    # Two-factor authentication (TOTP, RFC 6238). The secret is encrypted at
    # rest (services/two_factor_service.py); recovery codes are stored hashed
    # (JSON list); two_factor_last_step stops a code from being used twice.
    two_factor_enabled = Column(Boolean, nullable=False, default=False, server_default=sa.false())
    two_factor_secret = Column(Text)
    two_factor_pending_secret = Column(Text)
    two_factor_recovery_codes = Column(Text)
    two_factor_last_step = Column(Integer)
    two_factor_enabled_at = Column(DateTime)
    # Set when an administrator gives the user a password (a new account or a
    # reset): every permission-protected request answers 403
    # password_change_required until the user picks their own (Phase 7).
    must_change_password = Column(Boolean, nullable=False, default=False, server_default=sa.false())
    password_changed_at = Column(DateTime)
    
    # Relationships
    role = relationship("Role", back_populates="users")
    journal_entries = relationship("JournalEntry", back_populates="created_by_user", foreign_keys="JournalEntry.created_by")
    audit_logs = relationship("AuditLog", back_populates="user")

# Chart of Accounts
class Account(db.Model):
    __tablename__ = 'accounts'
    
    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))  # Arabic name
    account_type = Column(Enum(AccountType), nullable=False)
    parent_id = Column(Integer, ForeignKey('accounts.id'))
    level = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Classification (G03). normal_balance is 'debit' or 'credit'; NULL means
    # "the usual side for the account type" (see utils.account_rules).
    normal_balance = Column(String(6))
    is_contra = Column(Boolean, nullable=False, default=False, server_default=sa.false())
    # current_asset, non_current_asset, current_liability, non_current_liability,
    # net_assets_unrestricted, net_assets_restricted, revenue, expense
    statement_classification = Column(String(40))
    # program, management_general, fundraising (expense accounts)
    functional_class = Column(String(30))
    # Header accounts group others and take no postings
    is_postable = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    # Revenue carrying a donor restriction (G22): closed at year end to the
    # restricted net assets account instead of the unrestricted one
    donor_restricted = Column(Boolean, nullable=False, default=False, server_default=sa.false())

    # Relationships
    parent = relationship("Account", remote_side=[id], backref="children")
    journal_entry_lines = relationship("JournalEntryLine", back_populates="account")
    
    @hybrid_property
    def full_name(self):
        if self.parent:
            return f"{self.parent.full_name} > {self.name}"
        return self.name

# Cost Centers and Projects
class CostCenter(db.Model):
    __tablename__ = 'cost_centers'
    
    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    description = Column(Text)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    projects = relationship("Project", back_populates="cost_center")
    journal_entry_lines = relationship("JournalEntryLine", back_populates="cost_center")

class Project(db.Model):
    __tablename__ = 'projects'
    
    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    description = Column(Text)
    start_date = Column(Date)
    end_date = Column(Date)
    budget_amount = Column(Numeric(15, 2))
    is_active = Column(Boolean, default=True)
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id'))
    created_at = Column(DateTime, default=datetime.utcnow)
    # Lifecycle (G23): planning, active, on_hold, closed. A closed project takes no postings.
    status = Column(String(20), nullable=False, default='active', server_default='active')
    org_unit_id = Column(Integer, ForeignKey('org_units.id', name='fk_project_org_unit'))
    manager_id = Column(Integer, ForeignKey('users.id', name='fk_project_manager_users'))
    closed_by = Column(Integer, ForeignKey('users.id', name='fk_project_closed_by_users'))
    closed_at = Column(DateTime)
    closure_notes = Column(Text)

    # Relationships
    cost_center = relationship("CostCenter", back_populates="projects")
    grants = relationship("Grant", back_populates="project")
    journal_entry_lines = relationship("JournalEntryLine", back_populates="project")
    budgets = relationship("Budget", back_populates="project")

# Currency Management
class Currency(db.Model):
    __tablename__ = 'currencies'
    
    id = Column(Integer, primary_key=True)
    code = Column(String(3), unique=True, nullable=False)  # USD, EUR, etc.
    name = Column(String(50), nullable=False)
    symbol = Column(String(5))
    is_base_currency = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    exchange_rates = relationship("ExchangeRate", back_populates="currency")
    journal_entries = relationship("JournalEntry", back_populates="currency")

class ExchangeRate(db.Model):
    __tablename__ = 'exchange_rates'
    
    id = Column(Integer, primary_key=True)
    currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    rate_date = Column(Date, nullable=False)
    rate = Column(Numeric(10, 6), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    currency = relationship("Currency", back_populates="exchange_rates")

# Journal Entries
class JournalEntry(db.Model):
    __tablename__ = 'journal_entries'
    
    id = Column(Integer, primary_key=True)
    entry_number = Column(String(20), unique=True, nullable=False)
    entry_date = Column(Date, nullable=False)
    description = Column(Text, nullable=False)
    entry_type = Column(Enum(JournalEntryType), default=JournalEntryType.MANUAL)
    reference_number = Column(String(50))
    total_debit = Column(Numeric(15, 2), default=0)
    total_credit = Column(Numeric(15, 2), default=0)
    currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    exchange_rate = Column(Numeric(10, 6), default=1)
    is_posted = Column(Boolean, default=False)
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    posted_at = Column(DateTime)
    # Workflow (G12): draft -> submitted -> approved -> posted (rejected goes back to draft)
    status = Column(String(20), nullable=False, default='draft', server_default='draft')
    # What produced the entry: manual, reversal, closing, revaluation, depreciation, import, ...
    source = Column(String(30), nullable=False, default='manual', server_default='manual')
    submitted_by = Column(Integer, ForeignKey('users.id', name='fk_journal_entries_submitted_by_users'))
    submitted_at = Column(DateTime)
    approved_by = Column(Integer, ForeignKey('users.id', name='fk_journal_entries_approved_by_users'))
    approved_at = Column(DateTime)
    posted_by = Column(Integer, ForeignKey('users.id', name='fk_journal_entries_posted_by_users'))
    review_notes = Column(Text)
    
    # Relationships
    currency = relationship("Currency", back_populates="journal_entries")
    created_by_user = relationship("User", back_populates="journal_entries", foreign_keys=[created_by])
    submitter = relationship("User", foreign_keys=[submitted_by])
    approver = relationship("User", foreign_keys=[approved_by])
    poster = relationship("User", foreign_keys=[posted_by])
    lines = relationship("JournalEntryLine", back_populates="journal_entry", cascade="all, delete-orphan")

class JournalEntryLine(db.Model):
    __tablename__ = 'journal_entry_lines'
    
    id = Column(Integer, primary_key=True)
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id'), nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id'), nullable=False)
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id'))
    project_id = Column(Integer, ForeignKey('projects.id'))
    description = Column(Text)
    debit_amount = Column(Numeric(15, 2), default=0)
    credit_amount = Column(Numeric(15, 2), default=0)
    line_number = Column(Integer, nullable=False)
    # Amounts in the base currency (G16), fixed when the line is written
    base_debit = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    base_credit = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    # Donor reporting dimensions (G14)
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_jel_grant'))
    activity_id = Column(Integer, ForeignKey('project_activities.id', name='fk_jel_activity'))
    budget_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_jel_budget_line'))
    
    # Relationships
    journal_entry = relationship("JournalEntry", back_populates="lines")
    grant = relationship("Grant")
    activity = relationship("ProjectActivity")
    budget_line = relationship("BudgetLine")
    account = relationship("Account", back_populates="journal_entry_lines")
    cost_center = relationship("CostCenter", back_populates="journal_entry_lines")
    project = relationship("Project", back_populates="journal_entry_lines")

# Grant and Funding Management
class Donor(db.Model):
    __tablename__ = 'donors'
    
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    contact_person = Column(String(100))
    email = Column(String(100))
    phone = Column(String(20))
    address = Column(Text)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    grants = relationship("Grant", back_populates="donor")

class Grant(db.Model):
    __tablename__ = 'grants'
    
    id = Column(Integer, primary_key=True)
    grant_number = Column(String(50), unique=True, nullable=False)
    title = Column(String(200), nullable=False)
    title_ar = Column(String(200))
    donor_id = Column(Integer, ForeignKey('donors.id'), nullable=False)
    project_id = Column(Integer, ForeignKey('projects.id'))
    amount = Column(Numeric(15, 2), nullable=False)
    currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(Enum(GrantStatus), default=GrantStatus.ACTIVE)
    conditions = Column(Text)
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Advanced grant management (G22)
    # on_receipt: revenue is recorded when a tranche is received.
    # on_award: the whole grant is recorded as revenue and a receivable when it
    # is recognized; tranches then collect the receivable.
    revenue_recognition = Column(String(20), nullable=False, default='on_receipt', server_default='on_receipt')
    recognition_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_grant_recognition_entry'))
    # Restricted revenue account of the grant (default: the 4100 grant revenue account)
    revenue_account_id = Column(Integer, ForeignKey('accounts.id', name='fk_grant_revenue_account'))
    # Organization's own contribution the donor requires (co-funding), in grant currency
    cost_share_amount = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    # Overspend allowed on a donor budget category without a donor amendment (%)
    flexibility_pct = Column(Numeric(5, 2), nullable=False, default=10, server_default='10')
    closed_by = Column(Integer, ForeignKey('users.id', name='fk_grant_closed_by_users'))
    closed_at = Column(DateTime)
    closeout_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_grant_closeout_entry'))
    closeout_treatment = Column(String(20))  # refund, retain
    closeout_notes = Column(Text)

    # Relationships
    donor = relationship("Donor", back_populates="grants")
    project = relationship("Project", back_populates="grants")
    currency = relationship("Currency")

# Supplier Management
class Supplier(db.Model):
    __tablename__ = 'suppliers'
    
    id = Column(Integer, primary_key=True)
    supplier_number = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    contact_person = Column(String(100))
    email = Column(String(100))
    phone = Column(String(20))
    address = Column(Text)
    tax_number = Column(String(50))
    payment_terms = Column(String(50))
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    purchase_orders = relationship("PurchaseOrder", back_populates="supplier")
    invoices = relationship("SupplierInvoice", back_populates="supplier")

class PurchaseOrder(db.Model):
    __tablename__ = 'purchase_orders'
    
    id = Column(Integer, primary_key=True)
    po_number = Column(String(20), unique=True, nullable=False)
    supplier_id = Column(Integer, ForeignKey('suppliers.id'), nullable=False)
    order_date = Column(Date, nullable=False)
    delivery_date = Column(Date)
    total_amount = Column(Numeric(15, 2), default=0)
    currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    status = Column(String(20), default='pending')
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_po_project'))
    created_by = Column(Integer, ForeignKey('users.id', name='fk_po_created_by_users'))
    # Procurement trail (G24)
    purchase_requisition_id = Column(Integer, ForeignKey('purchase_requisitions.id', name='fk_po_requisition'))
    quotation_id = Column(Integer, ForeignKey('quotations.id', name='fk_po_quotation'))
    procurement_method = Column(String(20))  # direct, rfq, tender
    
    # Relationships
    supplier = relationship("Supplier", back_populates="purchase_orders")
    currency = relationship("Currency")
    lines = relationship("PurchaseOrderLine", back_populates="purchase_order", cascade="all, delete-orphan")

class PurchaseOrderLine(db.Model):
    __tablename__ = 'purchase_order_lines'
    
    id = Column(Integer, primary_key=True)
    purchase_order_id = Column(Integer, ForeignKey('purchase_orders.id'), nullable=False)
    description = Column(String(200), nullable=False)
    quantity = Column(Numeric(10, 2), nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)
    total_amount = Column(Numeric(15, 2), nullable=False)
    line_number = Column(Integer, nullable=False)
    # Commitment dimensions (G19)
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_pol_account'))
    budget_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_pol_budget_line'))
    
    # Relationships
    purchase_order = relationship("PurchaseOrder", back_populates="lines")
    account = relationship("Account")
    budget_line = relationship("BudgetLine")

class SupplierInvoice(db.Model):
    __tablename__ = 'supplier_invoices'
    
    id = Column(Integer, primary_key=True)
    invoice_number = Column(String(50), nullable=False)
    supplier_id = Column(Integer, ForeignKey('suppliers.id'), nullable=False)
    invoice_date = Column(Date, nullable=False)
    due_date = Column(Date)
    total_amount = Column(Numeric(15, 2), nullable=False)
    paid_amount = Column(Numeric(15, 2), default=0)
    currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    # draft -> pending (approved & posted, unpaid) -> partial -> paid; draft -> cancelled
    status = Column(String(20), default='pending')
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    exchange_rate = Column(Numeric(10, 6), nullable=False, default=1, server_default='1')
    purchase_order_id = Column(Integer, ForeignKey('purchase_orders.id', name='fk_invoice_po'))
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_invoice_journal_entry'))
    created_by = Column(Integer, ForeignKey('users.id', name='fk_invoice_created_by_users'))
    approved_by = Column(Integer, ForeignKey('users.id', name='fk_invoice_approved_by_users'))
    approved_at = Column(DateTime)
    
    # Relationships
    supplier = relationship("Supplier", back_populates="invoices")
    currency = relationship("Currency")
    payments = relationship("Payment", back_populates="invoice")
    lines = relationship("SupplierInvoiceLine", back_populates="invoice", cascade="all, delete-orphan",
                         order_by="SupplierInvoiceLine.line_number")
    purchase_order = relationship("PurchaseOrder")
    journal_entry = relationship("JournalEntry", foreign_keys=[journal_entry_id])


class SupplierInvoiceLine(db.Model):
    """What the invoice is for: the account debited when it is approved (G17)."""
    __tablename__ = 'supplier_invoice_lines'

    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey('supplier_invoices.id', name='fk_sil_invoice'), nullable=False)
    line_number = Column(Integer, nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_sil_account'), nullable=False)
    description = Column(String(200))
    amount = Column(Numeric(15, 2), nullable=False)
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id', name='fk_sil_cost_center'))
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_sil_project'))
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_sil_grant'))
    activity_id = Column(Integer, ForeignKey('project_activities.id', name='fk_sil_activity'))
    budget_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_sil_budget_line'))
    # Three-way match (G24): the purchase order line billed and the quantity
    po_line_id = Column(Integer, ForeignKey('purchase_order_lines.id', name='fk_sil_po_line'))
    quantity = Column(Numeric(10, 2))

    invoice = relationship("SupplierInvoice", back_populates="lines")
    account = relationship("Account")

class Payment(db.Model):
    __tablename__ = 'payments'
    
    id = Column(Integer, primary_key=True)
    payment_number = Column(String(20), unique=True, nullable=False)
    invoice_id = Column(Integer, ForeignKey('supplier_invoices.id'), nullable=False)
    payment_date = Column(Date, nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)
    payment_method = Column(String(50))
    reference_number = Column(String(50))
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    bank_account_id = Column(Integer, ForeignKey('bank_accounts.id', name='fk_payment_bank_account'))
    exchange_rate = Column(Numeric(10, 6), nullable=False, default=1, server_default='1')
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_payment_journal_entry'))
    created_by = Column(Integer, ForeignKey('users.id', name='fk_payment_created_by_users'))
    
    # Relationships
    invoice = relationship("SupplierInvoice", back_populates="payments")
    bank_account = relationship("BankAccount")
    journal_entry = relationship("JournalEntry", foreign_keys=[journal_entry_id])

# Fixed Assets
class FixedAsset(db.Model):
    __tablename__ = 'fixed_assets'
    
    id = Column(Integer, primary_key=True)
    asset_number = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    description = Column(Text)
    purchase_date = Column(Date, nullable=False)
    purchase_cost = Column(Numeric(15, 2), nullable=False)
    useful_life_years = Column(Integer, nullable=False)
    depreciation_method = Column(Enum(AssetDepreciationMethod), default=AssetDepreciationMethod.STRAIGHT_LINE)
    salvage_value = Column(Numeric(15, 2), default=0)
    accumulated_depreciation = Column(Numeric(15, 2), default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Ledger links (G21). The cost account holds the asset; depreciation is
    # debited to the expense account and credited to the accumulated
    # depreciation (contra) account. NULL expense/accumulated accounts fall
    # back to the organization defaults (OrganizationSettings).
    asset_account_id = Column(Integer, ForeignKey('accounts.id', name='fk_asset_account'))
    accumulated_depreciation_account_id = Column(Integer, ForeignKey('accounts.id', name='fk_asset_accum_account'))
    depreciation_expense_account_id = Column(Integer, ForeignKey('accounts.id', name='fk_asset_expense_account'))
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id', name='fk_asset_cost_center'))
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_asset_project'))
    
    # Relationships
    depreciation_entries = relationship("DepreciationEntry", back_populates="asset")
    asset_account = relationship("Account", foreign_keys=[asset_account_id])
    accumulated_depreciation_account = relationship("Account", foreign_keys=[accumulated_depreciation_account_id])
    depreciation_expense_account = relationship("Account", foreign_keys=[depreciation_expense_account_id])
    
    @hybrid_property
    def annual_depreciation(self):
        return (self.purchase_cost - self.salvage_value) / self.useful_life_years
    
    @hybrid_property
    def net_book_value(self):
        return self.purchase_cost - self.accumulated_depreciation

class DepreciationEntry(db.Model):
    __tablename__ = 'depreciation_entries'
    # One charge per asset and month-end: a re-run of the monthly job is a no-op
    __table_args__ = (sa.UniqueConstraint('asset_id', 'entry_date', name='uq_depreciation_asset_date'),)
    
    id = Column(Integer, primary_key=True)
    asset_id = Column(Integer, ForeignKey('fixed_assets.id'), nullable=False)
    entry_date = Column(Date, nullable=False)
    depreciation_amount = Column(Numeric(15, 2), nullable=False)
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id'))
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    asset = relationship("FixedAsset", back_populates="depreciation_entries")
    journal_entry = relationship("JournalEntry")

# Budget Management
class Budget(db.Model):
    __tablename__ = 'budgets'
    
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    description = Column(Text)
    budget_year = Column(Integer, nullable=False)
    project_id = Column(Integer, ForeignKey('projects.id'))
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    total_budget = Column(Numeric(15, 2), default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Workflow: draft -> submitted -> approved (or back to draft when rejected).
    # Only drafts can be edited or deleted.
    status = Column(String(20), nullable=False, default='draft', server_default='draft')
    created_by = Column(Integer, ForeignKey('users.id'))
    submitted_by = Column(Integer, ForeignKey('users.id'))
    submitted_at = Column(DateTime)
    approved_by = Column(Integer, ForeignKey('users.id'))
    approved_at = Column(DateTime)
    review_notes = Column(Text)
    # Revisions (G19): an approved budget changes only through an approved
    # BudgetRevision (or a BudgetTransfer); each applied revision adds 1.
    version = Column(Integer, nullable=False, default=1, server_default='1')
    
    # Relationships
    project = relationship("Project", back_populates="budgets")
    creator = relationship("User", foreign_keys=[created_by])
    submitter = relationship("User", foreign_keys=[submitted_by])
    approver = relationship("User", foreign_keys=[approved_by])
    lines = relationship("BudgetLine", back_populates="budget", cascade="all, delete-orphan")

class BudgetLine(db.Model):
    __tablename__ = 'budget_lines'
    
    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey('budgets.id'), nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id'), nullable=False)
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id'))
    budgeted_amount = Column(Numeric(15, 2), nullable=False)
    period_month = Column(Integer)  # 1-12 for monthly budgets
    notes = Column(Text)
    
    # Relationships
    budget = relationship("Budget", back_populates="lines")
    account = relationship("Account")
    cost_center = relationship("CostCenter")

# Audit Trail
class AuditLog(db.Model):
    __tablename__ = 'audit_logs'
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    table_name = Column(String(50), nullable=False)
    record_id = Column(Integer, nullable=False)
    action = Column(String(50), nullable=False)  # INSERT, UPDATE, DELETE, LOGIN_SUCCESS, ...
    old_values = Column(Text)  # JSON string of old values
    new_values = Column(Text)  # JSON string of new values
    timestamp = Column(DateTime, default=datetime.utcnow)
    ip_address = Column(String(45))
    user_agent = Column(String(200))
    
    # Relationships
    user = relationship("User", back_populates="audit_logs")


# Append-only in the database too (triggers; migration 0009 for migrated databases)
from utils import audit_guard as _audit_guard  # noqa: E402
_audit_guard.install(AuditLog.__table__)

# JWT revocation
class TokenBlocklist(db.Model):
    """Individually revoked tokens (logout)."""
    __tablename__ = 'token_blocklist'

    id = Column(Integer, primary_key=True)
    jti = Column(String(64), unique=True, nullable=False, index=True)
    token_type = Column(String(10), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    expires_at = Column(DateTime, nullable=False)  # rows can be purged after this
    created_at = Column(DateTime, default=datetime.utcnow)


class UserTokenRevocation(db.Model):
    """Every token of a user issued before revoked_before is invalid
    (logout from all sessions, password change/reset, deactivation)."""
    __tablename__ = 'user_token_revocations'

    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    revoked_before = Column(DateTime, nullable=False)


# Authentication state shared by every Gunicorn worker and kept across restarts
# (it used to live in per-process dictionaries).
class UserSession(db.Model):
    """A login session. Access and refresh tokens carry its id; revoking the
    session invalidates both."""
    __tablename__ = 'user_sessions'

    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    ip_address = Column(String(45))
    user_agent = Column(String(200))
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_activity = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime)


class LoginAttempt(db.Model):
    """Failed login and password-reset requests, counted for lockout."""
    __tablename__ = 'login_attempts'

    id = Column(Integer, primary_key=True)
    kind = Column(String(20), nullable=False)  # 'login' or 'reset'
    ip_address = Column(String(45), nullable=False)
    username = Column(String(100))
    attempted_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class IpLockout(db.Model):
    __tablename__ = 'ip_lockouts'

    ip_address = Column(String(45), primary_key=True)
    locked_until = Column(DateTime, nullable=False)


class PasswordResetToken(db.Model):
    """Only the SHA-256 of the token is stored: a database leak does not give
    usable reset links."""
    __tablename__ = 'password_reset_tokens'

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    ip_address = Column(String(45))
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime)


# Organization Settings
class OrganizationSettings(db.Model):
    __tablename__ = 'organization_settings'
    
    id = Column(Integer, primary_key=True)
    organization_name = Column(String(200), nullable=False)
    organization_name_ar = Column(String(200))
    logo_url = Column(String(500))
    address = Column(Text)
    phone = Column(String(20))
    email = Column(String(100))
    website = Column(String(200))
    tax_number = Column(String(50))
    base_currency_id = Column(Integer, ForeignKey('currencies.id'), nullable=False)
    fiscal_year_start = Column(Date)
    fiscal_year_end = Column(Date)
    default_language = Column(String(10), default='en')
    date_format = Column(String(20), default='DD/MM/YYYY')
    time_zone = Column(String(50), default='UTC')
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # Accounting policies (Phase 3)
    # Entries whose base total reaches this amount need approval before posting.
    # 0 = every manual entry needs approval.
    journal_approval_threshold = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    # The person who prepares an entry may not approve or post it.
    enforce_segregation_of_duties = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    # Year-end closing moves the surplus/deficit to this net assets account
    closing_account_code = Column(String(20), nullable=False, default='3100', server_default='3100')
    fx_gain_account_code = Column(String(20), nullable=False, default='4400', server_default='4400')
    fx_loss_account_code = Column(String(20), nullable=False, default='5600', server_default='5600')
    ap_account_code = Column(String(20), nullable=False, default='2110', server_default='2110')
    advance_account_code = Column(String(20), nullable=False, default='1130', server_default='1130')
    # off / warn / block: what happens when spending exceeds the available budget (G19)
    budget_control_mode = Column(String(10), nullable=False, default='warn', server_default='warn')
    # Document types that need an attachment before approval (G26), comma separated,
    # and the amount from which the rule applies (0 = always)
    attachment_required_types = Column(String(200), nullable=False, default='supplier_invoice,voucher',
                                       server_default='supplier_invoice,voucher')
    attachment_required_threshold = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    # Grants (G22)
    restricted_net_assets_code = Column(String(20), nullable=False, default='3200', server_default='3200')
    grant_receivable_account_code = Column(String(20), nullable=False, default='1121', server_default='1121')
    grant_revenue_account_code = Column(String(20), nullable=False, default='4100', server_default='4100')
    # Net assets released from restriction: debited on the restricted side,
    # credited on the unrestricted side (both revenue accounts, net zero)
    release_restricted_account_code = Column(String(20), nullable=False, default='4910', server_default='4910')
    release_unrestricted_account_code = Column(String(20), nullable=False, default='4920', server_default='4920')
    # Unspent funds owed back to donors at closeout
    donor_refund_account_code = Column(String(20), nullable=False, default='2130', server_default='2130')
    # Procurement (G24): supplier invoices from this base amount need a purchase
    # order and a matching goods receipt (NULL = no requirement)
    invoice_po_required_threshold = Column(Numeric(15, 2))
    # Price difference allowed between invoice and purchase order (%)
    match_tolerance_pct = Column(Numeric(5, 2), nullable=False, default=0, server_default='0')
    # Fixed assets (G21): default depreciation accounts, and whether the
    # monthly job posts its entry or leaves it submitted for review/approval
    depreciation_expense_account_code = Column(String(20), nullable=False, default='5500', server_default='5500')
    accumulated_depreciation_account_code = Column(String(20), nullable=False, default='1220', server_default='1220')
    auto_post_depreciation = Column(Boolean, nullable=False, default=False, server_default=sa.false())

    # Relationships
    base_currency = relationship("Currency")


class FiscalYear(db.Model):
    """A financial year split into accounting periods (G10)."""
    __tablename__ = 'fiscal_years'

    id = Column(Integer, primary_key=True)
    name = Column(String(20), unique=True, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(String(20), nullable=False, default='open', server_default='open')  # open, closed
    closing_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_fiscal_years_closing_entry'))
    closed_by = Column(Integer, ForeignKey('users.id', name='fk_fiscal_years_closed_by_users'))
    closed_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

    periods = relationship("AccountingPeriod", back_populates="fiscal_year",
                           order_by="AccountingPeriod.period_number", cascade="all, delete-orphan")
    closing_entry = relationship("JournalEntry", foreign_keys=[closing_entry_id])


class AccountingPeriod(db.Model):
    """open: postings allowed. closed: no postings, can be reopened.
    locked: no postings, final."""
    __tablename__ = 'accounting_periods'
    __table_args__ = (sa.UniqueConstraint('fiscal_year_id', 'period_number', name='uq_period_number'),)

    id = Column(Integer, primary_key=True)
    fiscal_year_id = Column(Integer, ForeignKey('fiscal_years.id', name='fk_periods_fiscal_year'), nullable=False)
    period_number = Column(Integer, nullable=False)
    name = Column(String(30), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(String(20), nullable=False, default='open', server_default='open')
    closed_by = Column(Integer, ForeignKey('users.id', name='fk_periods_closed_by_users'))
    closed_at = Column(DateTime)

    fiscal_year = relationship("FiscalYear", back_populates="periods")


class ProjectActivity(db.Model):
    """An activity of a project's work plan (G14 reporting dimension)."""
    __tablename__ = 'project_activities'
    __table_args__ = (sa.UniqueConstraint('project_id', 'code', name='uq_activity_code'),)

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_activity_project'), nullable=False)
    code = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_at = Column(DateTime, default=datetime.utcnow)
    # Work plan (G23)
    description = Column(Text)
    start_date = Column(Date)
    end_date = Column(Date)
    planned_budget = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    responsible_user_id = Column(Integer, ForeignKey('users.id', name='fk_activity_responsible_users'))
    # planned, in_progress, completed, cancelled
    status = Column(String(20), nullable=False, default='planned', server_default='planned')
    progress_pct = Column(Numeric(5, 2), nullable=False, default=0, server_default='0')

    project = relationship("Project")


class BudgetRevision(db.Model):
    """A proposed change to an approved budget (G19): submitted -> approved
    (applied, budget version + 1) or rejected. changes / snapshot are JSON."""
    __tablename__ = 'budget_revisions'

    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey('budgets.id', name='fk_br_budget'), nullable=False)
    version = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default='submitted', server_default='submitted')
    reason = Column(Text, nullable=False)
    changes = Column(Text, nullable=False)
    snapshot = Column(Text)
    created_by = Column(Integer, ForeignKey('users.id', name='fk_br_created_by_users'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    reviewed_by = Column(Integer, ForeignKey('users.id', name='fk_br_reviewed_by_users'))
    reviewed_at = Column(DateTime)
    review_notes = Column(Text)


class BudgetTransfer(db.Model):
    """Moving budget between lines of an approved budget (G19)."""
    __tablename__ = 'budget_transfers'

    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey('budgets.id', name='fk_bt_budget'), nullable=False)
    from_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_bt_from_line'), nullable=False)
    to_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_bt_to_line'), nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)
    reason = Column(Text, nullable=False)
    created_by = Column(Integer, ForeignKey('users.id', name='fk_bt_created_by_users'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class BankAccount(db.Model):
    """A bank or cash account and the ledger account that carries it (G18)."""
    __tablename__ = 'bank_accounts'

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_bank_account_gl'), nullable=False, unique=True)
    bank_name = Column(String(100))
    account_number = Column(String(50))
    currency_id = Column(Integer, ForeignKey('currencies.id', name='fk_bank_account_currency'), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_at = Column(DateTime, default=datetime.utcnow)

    account = relationship("Account")
    currency = relationship("Currency")


class Voucher(db.Model):
    """Receipt or payment voucher (G18): draft -> posted (approved by another
    user, which posts the entry) or cancelled."""
    __tablename__ = 'vouchers'

    id = Column(Integer, primary_key=True)
    voucher_number = Column(String(20), unique=True, nullable=False)
    voucher_type = Column(String(10), nullable=False)  # receipt / payment
    voucher_date = Column(Date, nullable=False)
    bank_account_id = Column(Integer, ForeignKey('bank_accounts.id', name='fk_voucher_bank_account'), nullable=False)
    counterparty = Column(String(200))
    description = Column(Text, nullable=False)
    reference_number = Column(String(50))
    amount = Column(Numeric(15, 2), nullable=False)
    exchange_rate = Column(Numeric(10, 6), nullable=False, default=1, server_default='1')
    status = Column(String(20), nullable=False, default='draft', server_default='draft')
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_voucher_journal_entry'))
    created_by = Column(Integer, ForeignKey('users.id', name='fk_voucher_created_by_users'), nullable=False)
    approved_by = Column(Integer, ForeignKey('users.id', name='fk_voucher_approved_by_users'))
    approved_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

    bank_account = relationship("BankAccount")
    lines = relationship("VoucherLine", back_populates="voucher", cascade="all, delete-orphan",
                         order_by="VoucherLine.line_number")
    journal_entry = relationship("JournalEntry", foreign_keys=[journal_entry_id])


class VoucherLine(db.Model):
    __tablename__ = 'voucher_lines'

    id = Column(Integer, primary_key=True)
    voucher_id = Column(Integer, ForeignKey('vouchers.id', name='fk_vl_voucher'), nullable=False)
    line_number = Column(Integer, nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_vl_account'), nullable=False)
    description = Column(String(200))
    amount = Column(Numeric(15, 2), nullable=False)
    cost_center_id = Column(Integer, ForeignKey('cost_centers.id', name='fk_vl_cost_center'))
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_vl_project'))
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_vl_grant'))
    activity_id = Column(Integer, ForeignKey('project_activities.id', name='fk_vl_activity'))
    budget_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_vl_budget_line'))

    voucher = relationship("Voucher", back_populates="lines")
    account = relationship("Account")


class BankStatement(db.Model):
    __tablename__ = 'bank_statements'

    id = Column(Integer, primary_key=True)
    bank_account_id = Column(Integer, ForeignKey('bank_accounts.id', name='fk_bs_bank_account'), nullable=False)
    statement_date = Column(Date, nullable=False)
    opening_balance = Column(Numeric(15, 2), nullable=False, default=0)
    closing_balance = Column(Numeric(15, 2), nullable=False)
    filename = Column(String(200))
    imported_by = Column(Integer, ForeignKey('users.id', name='fk_bs_imported_by_users'), nullable=False)
    imported_at = Column(DateTime, default=datetime.utcnow)

    bank_account = relationship("BankAccount")
    lines = relationship("BankStatementLine", back_populates="statement", cascade="all, delete-orphan",
                         order_by="BankStatementLine.id")


class BankStatementLine(db.Model):
    """One bank transaction. amount > 0 is money in, < 0 money out."""
    __tablename__ = 'bank_statement_lines'

    id = Column(Integer, primary_key=True)
    statement_id = Column(Integer, ForeignKey('bank_statements.id', name='fk_bsl_statement'), nullable=False)
    transaction_date = Column(Date, nullable=False)
    description = Column(String(300))
    reference = Column(String(100))
    amount = Column(Numeric(15, 2), nullable=False)
    matched_line_id = Column(Integer, ForeignKey('journal_entry_lines.id', name='fk_bsl_matched_line'), unique=True)
    matched_at = Column(DateTime)
    matched_by = Column(Integer, ForeignKey('users.id', name='fk_bsl_matched_by_users'))

    statement = relationship("BankStatement", back_populates="lines")
    matched_line = relationship("JournalEntryLine")


class StaffAdvance(db.Model):
    """Cash advanced to staff (G18): draft -> issued -> settled (expenses and
    refunds account for the whole amount). Issue: Dr advances / Cr bank.
    Settlement: Dr expense / Cr advances. Refund: Dr bank / Cr advances."""
    __tablename__ = 'staff_advances'

    id = Column(Integer, primary_key=True)
    advance_number = Column(String(20), unique=True, nullable=False)
    employee_name = Column(String(100), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id', name='fk_advance_user'))
    purpose = Column(Text, nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)
    request_date = Column(Date, nullable=False)
    bank_account_id = Column(Integer, ForeignKey('bank_accounts.id', name='fk_advance_bank_account'), nullable=False)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_advance_project'))
    status = Column(String(20), nullable=False, default='draft', server_default='draft')
    settled_amount = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    refunded_amount = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    issue_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_advance_issue_entry'))
    created_by = Column(Integer, ForeignKey('users.id', name='fk_advance_created_by_users'), nullable=False)
    approved_by = Column(Integer, ForeignKey('users.id', name='fk_advance_approved_by_users'))
    issued_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

    bank_account = relationship("BankAccount")
    issue_entry = relationship("JournalEntry", foreign_keys=[issue_entry_id])


class Attachment(db.Model):
    """A supporting document stored on disk (G26)."""
    __tablename__ = 'attachments'
    __table_args__ = (sa.Index('ix_attachments_entity', 'entity_type', 'entity_id'),)

    id = Column(Integer, primary_key=True)
    entity_type = Column(String(30), nullable=False)
    entity_id = Column(Integer, nullable=False)
    filename = Column(String(255), nullable=False)
    stored_name = Column(String(64), nullable=False, unique=True)
    content_type = Column(String(100))
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    description = Column(String(200))
    uploaded_by = Column(Integer, ForeignKey('users.id', name='fk_attachment_uploaded_by_users'), nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow)


# ============================================================ Phase 4, batch A
# Advanced grants (G22)

class GrantTranche(db.Model):
    """A scheduled instalment of a grant: planned -> received (posted to the
    ledger) or cancelled."""
    __tablename__ = 'grant_tranches'
    __table_args__ = (sa.UniqueConstraint('grant_id', 'tranche_number', name='uq_grant_tranche_number'),)

    id = Column(Integer, primary_key=True)
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_tranche_grant'), nullable=False)
    tranche_number = Column(Integer, nullable=False)
    description = Column(String(200))
    expected_date = Column(Date, nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)  # grant currency
    conditions = Column(Text)  # e.g. "financial report of Q1 accepted"
    status = Column(String(20), nullable=False, default='planned', server_default='planned')
    received_date = Column(Date)
    received_amount = Column(Numeric(15, 2))
    exchange_rate = Column(Numeric(12, 6))
    bank_account_id = Column(Integer, ForeignKey('bank_accounts.id', name='fk_tranche_bank_account'))
    journal_entry_id = Column(Integer, ForeignKey('journal_entries.id', name='fk_tranche_journal_entry'))
    received_by = Column(Integer, ForeignKey('users.id', name='fk_tranche_received_by_users'))
    created_at = Column(DateTime, default=datetime.utcnow)

    grant = relationship("Grant", backref=sa.orm.backref("tranches", order_by="GrantTranche.tranche_number"))
    bank_account = relationship("BankAccount")
    journal_entry = relationship("JournalEntry", foreign_keys=[journal_entry_id])


grant_category_accounts = sa.Table(
    'grant_category_accounts', db.Model.metadata,
    Column('category_id', Integer, ForeignKey('grant_budget_categories.id', name='fk_gca_category',
                                              ondelete='CASCADE'), primary_key=True),
    Column('account_id', Integer, ForeignKey('accounts.id', name='fk_gca_account'), primary_key=True),
)


class GrantBudgetCategory(db.Model):
    """A line of the donor-approved budget (e.g. "Personnel", "Travel"),
    mapped to the accounts that count against it."""
    __tablename__ = 'grant_budget_categories'
    __table_args__ = (sa.UniqueConstraint('grant_id', 'code', name='uq_grant_category_code'),)

    id = Column(Integer, primary_key=True)
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_category_grant'), nullable=False)
    code = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    budgeted_amount = Column(Numeric(15, 2), nullable=False)  # grant currency
    # Overrides the grant's flexibility_pct when set
    flexibility_pct = Column(Numeric(5, 2))
    sort_order = Column(Integer, nullable=False, default=0, server_default='0')

    grant = relationship("Grant", backref=sa.orm.backref("budget_categories", order_by="GrantBudgetCategory.sort_order",
                                                         cascade="all, delete-orphan"))
    accounts = relationship("Account", secondary=grant_category_accounts)


class CostEligibilityRule(db.Model):
    """A donor's rule on what a grant may pay for. Applies to one grant, or to
    every grant of a donor. The account covers its sub-accounts.

    not_allowed   the account may not be charged to the grant
    max_amount    total charged to the account may not exceed `value` (grant currency)
    max_percent   total charged to the account may not exceed `value` % of the grant
    """
    __tablename__ = 'cost_eligibility_rules'

    id = Column(Integer, primary_key=True)
    donor_id = Column(Integer, ForeignKey('donors.id', name='fk_rule_donor'))
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_rule_grant'))
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_rule_account'), nullable=False)
    rule_type = Column(String(20), nullable=False)
    value = Column(Numeric(15, 2))
    description = Column(String(300))
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_by = Column(Integer, ForeignKey('users.id', name='fk_rule_created_by_users'))
    created_at = Column(DateTime, default=datetime.utcnow)

    donor = relationship("Donor")
    grant = relationship("Grant")
    account = relationship("Account")


# Project management and MEL (G23)

class ProjectMilestone(db.Model):
    __tablename__ = 'project_milestones'

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_milestone_project'), nullable=False)
    activity_id = Column(Integer, ForeignKey('project_activities.id', name='fk_milestone_activity'))
    name = Column(String(200), nullable=False)
    due_date = Column(Date, nullable=False)
    status = Column(String(20), nullable=False, default='pending', server_default='pending')  # pending, achieved, cancelled
    achieved_date = Column(Date)
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project")
    activity = relationship("ProjectActivity")


class LogframeItem(db.Model):
    """One row of the logical framework: goal > outcome > output > activity."""
    __tablename__ = 'logframe_items'

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_logframe_project'), nullable=False)
    parent_id = Column(Integer, ForeignKey('logframe_items.id', name='fk_logframe_parent'))
    level = Column(String(20), nullable=False)  # goal, outcome, output, activity
    code = Column(String(20), nullable=False)
    statement = Column(Text, nullable=False)
    assumptions = Column(Text)
    activity_id = Column(Integer, ForeignKey('project_activities.id', name='fk_logframe_activity'))
    sort_order = Column(Integer, nullable=False, default=0, server_default='0')

    project = relationship("Project")
    parent = relationship("LogframeItem", remote_side=[id], backref="children")
    activity = relationship("ProjectActivity")


class Indicator(db.Model):
    __tablename__ = 'indicators'
    __table_args__ = (sa.UniqueConstraint('project_id', 'code', name='uq_indicator_code'),)

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_indicator_project'), nullable=False)
    logframe_item_id = Column(Integer, ForeignKey('logframe_items.id', name='fk_indicator_logframe'))
    code = Column(String(20), nullable=False)
    name = Column(String(300), nullable=False)
    unit = Column(String(50))
    baseline_value = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    target_value = Column(Numeric(15, 2), nullable=False)
    baseline_date = Column(Date)
    target_date = Column(Date)
    means_of_verification = Column(Text)
    frequency = Column(String(20))  # monthly, quarterly, annual
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project")
    logframe_item = relationship("LogframeItem")
    measurements = relationship("IndicatorMeasurement", back_populates="indicator", cascade="all, delete-orphan",
                                order_by="IndicatorMeasurement.measured_on")


class IndicatorMeasurement(db.Model):
    __tablename__ = 'indicator_measurements'

    id = Column(Integer, primary_key=True)
    indicator_id = Column(Integer, ForeignKey('indicators.id', name='fk_measurement_indicator'), nullable=False)
    measured_on = Column(Date, nullable=False)
    value = Column(Numeric(15, 2), nullable=False)
    notes = Column(Text)
    recorded_by = Column(Integer, ForeignKey('users.id', name='fk_measurement_recorded_by_users'))
    created_at = Column(DateTime, default=datetime.utcnow)

    indicator = relationship("Indicator", back_populates="measurements")



# ============================================================ Phase 4, batch B
# Organization structure and governance (G25)

class OrgUnit(db.Model):
    """A branch, office or department. Units form a tree."""
    __tablename__ = 'org_units'

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    name_ar = Column(String(100))
    unit_type = Column(String(20), nullable=False, default='department', server_default='department')
    parent_id = Column(Integer, ForeignKey('org_units.id', name='fk_org_unit_parent'))
    head_user_id = Column(Integer, ForeignKey('users.id', name='fk_org_unit_head_users'))
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_at = Column(DateTime, default=datetime.utcnow)

    parent = relationship("OrgUnit", remote_side=[id], backref="children")
    head = relationship("User", foreign_keys=[head_user_id])


class ApprovalRule(db.Model):
    """Approval matrix (G25): who may approve a document type in an amount
    band (base currency), optionally for one unit and the units below it.
    The approver is a role or a named user."""
    __tablename__ = 'approval_rules'

    id = Column(Integer, primary_key=True)
    document_type = Column(String(30), nullable=False)
    org_unit_id = Column(Integer, ForeignKey('org_units.id', name='fk_approval_rule_unit'))
    min_amount = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    max_amount = Column(Numeric(15, 2))  # exclusive; NULL = no upper limit
    approver_role_id = Column(Integer, ForeignKey('roles.id', name='fk_approval_rule_role'))
    approver_user_id = Column(Integer, ForeignKey('users.id', name='fk_approval_rule_user'))
    description = Column(String(200))
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_at = Column(DateTime, default=datetime.utcnow)

    org_unit = relationship("OrgUnit")
    approver_role = relationship("Role")
    approver_user = relationship("User", foreign_keys=[approver_user_id])


class Delegation(db.Model):
    """Temporary transfer of approval authority (G25)."""
    __tablename__ = 'delegations'

    id = Column(Integer, primary_key=True)
    delegator_id = Column(Integer, ForeignKey('users.id', name='fk_delegation_delegator'), nullable=False)
    delegate_id = Column(Integer, ForeignKey('users.id', name='fk_delegation_delegate'), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    document_types = Column(String(300))  # comma separated; NULL = all
    reason = Column(String(300))
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())
    created_by = Column(Integer, ForeignKey('users.id', name='fk_delegation_created_by'))
    created_at = Column(DateTime, default=datetime.utcnow)
    revoked_at = Column(DateTime)

    delegator = relationship("User", foreign_keys=[delegator_id])
    delegate = relationship("User", foreign_keys=[delegate_id])


# Procurement (G24)

class ProcurementThreshold(db.Model):
    """Procurement method by estimated value (base currency), for the
    organization (donor_id NULL) or for one donor's funds."""
    __tablename__ = 'procurement_thresholds'

    id = Column(Integer, primary_key=True)
    donor_id = Column(Integer, ForeignKey('donors.id', name='fk_threshold_donor'))
    min_amount = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    max_amount = Column(Numeric(15, 2))  # exclusive; NULL = no upper limit
    method = Column(String(20), nullable=False)  # direct, rfq, tender
    min_quotations = Column(Integer, nullable=False, default=1, server_default='1')
    description = Column(String(200))
    is_active = Column(Boolean, nullable=False, default=True, server_default=sa.true())

    donor = relationship("Donor")


class PurchaseRequisition(db.Model):
    """draft -> submitted -> approved -> ordered (a PO exists); or rejected
    (back to draft) / cancelled."""
    __tablename__ = 'purchase_requisitions'

    id = Column(Integer, primary_key=True)
    pr_number = Column(String(20), unique=True, nullable=False)
    request_date = Column(Date, nullable=False)
    needed_by = Column(Date)
    project_id = Column(Integer, ForeignKey('projects.id', name='fk_pr_project'))
    org_unit_id = Column(Integer, ForeignKey('org_units.id', name='fk_pr_org_unit'))
    currency_id = Column(Integer, ForeignKey('currencies.id', name='fk_pr_currency'), nullable=False)
    estimated_total = Column(Numeric(15, 2), nullable=False, default=0, server_default='0')
    justification = Column(Text)
    status = Column(String(20), nullable=False, default='draft', server_default='draft')
    created_by = Column(Integer, ForeignKey('users.id', name='fk_pr_created_by'), nullable=False)
    submitted_at = Column(DateTime)
    approved_by = Column(Integer, ForeignKey('users.id', name='fk_pr_approved_by'))
    approved_at = Column(DateTime)
    review_notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project")
    currency = relationship("Currency")
    lines = relationship("PurchaseRequisitionLine", back_populates="requisition", cascade="all, delete-orphan",
                         order_by="PurchaseRequisitionLine.line_number")


class PurchaseRequisitionLine(db.Model):
    __tablename__ = 'purchase_requisition_lines'

    id = Column(Integer, primary_key=True)
    requisition_id = Column(Integer, ForeignKey('purchase_requisitions.id', name='fk_prl_requisition'), nullable=False)
    line_number = Column(Integer, nullable=False)
    description = Column(String(200), nullable=False)
    quantity = Column(Numeric(10, 2), nullable=False)
    estimated_unit_price = Column(Numeric(15, 2), nullable=False)
    account_id = Column(Integer, ForeignKey('accounts.id', name='fk_prl_account'))
    budget_line_id = Column(Integer, ForeignKey('budget_lines.id', name='fk_prl_budget_line'))
    grant_id = Column(Integer, ForeignKey('grants.id', name='fk_prl_grant'))

    requisition = relationship("PurchaseRequisition", back_populates="lines")
    account = relationship("Account")


class RequestForQuotation(db.Model):
    """open (collecting quotations) -> awarded (PO created) or cancelled."""
    __tablename__ = 'requests_for_quotation'

    id = Column(Integer, primary_key=True)
    rfq_number = Column(String(20), unique=True, nullable=False)
    requisition_id = Column(Integer, ForeignKey('purchase_requisitions.id', name='fk_rfq_requisition'), nullable=False)
    issue_date = Column(Date, nullable=False)
    closing_date = Column(Date)
    method = Column(String(20), nullable=False, default='rfq', server_default='rfq')
    min_quotations = Column(Integer, nullable=False, default=1, server_default='1')
    status = Column(String(20), nullable=False, default='open', server_default='open')
    selection_justification = Column(Text)
    awarded_by = Column(Integer, ForeignKey('users.id', name='fk_rfq_awarded_by'))
    awarded_at = Column(DateTime)
    created_by = Column(Integer, ForeignKey('users.id', name='fk_rfq_created_by'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    requisition = relationship("PurchaseRequisition", backref="rfqs")
    quotations = relationship("Quotation", back_populates="rfq", cascade="all, delete-orphan",
                              order_by="Quotation.id")


class Quotation(db.Model):
    __tablename__ = 'quotations'

    id = Column(Integer, primary_key=True)
    rfq_id = Column(Integer, ForeignKey('requests_for_quotation.id', name='fk_quotation_rfq'), nullable=False)
    supplier_id = Column(Integer, ForeignKey('suppliers.id', name='fk_quotation_supplier'), nullable=False)
    quote_reference = Column(String(50))
    quote_date = Column(Date, nullable=False)
    valid_until = Column(Date)
    currency_id = Column(Integer, ForeignKey('currencies.id', name='fk_quotation_currency'), nullable=False)
    total_amount = Column(Numeric(15, 2), nullable=False)
    delivery_days = Column(Integer)
    notes = Column(Text)
    status = Column(String(20), nullable=False, default='received', server_default='received')  # received, selected, rejected
    created_at = Column(DateTime, default=datetime.utcnow)

    rfq = relationship("RequestForQuotation", back_populates="quotations")
    supplier = relationship("Supplier")
    currency = relationship("Currency")
    lines = relationship("QuotationLine", back_populates="quotation", cascade="all, delete-orphan")


class QuotationLine(db.Model):
    __tablename__ = 'quotation_lines'

    id = Column(Integer, primary_key=True)
    quotation_id = Column(Integer, ForeignKey('quotations.id', name='fk_ql_quotation'), nullable=False)
    requisition_line_id = Column(Integer, ForeignKey('purchase_requisition_lines.id', name='fk_ql_requisition_line'),
                                 nullable=False)
    unit_price = Column(Numeric(15, 2), nullable=False)

    quotation = relationship("Quotation", back_populates="lines")
    requisition_line = relationship("PurchaseRequisitionLine")


class GoodsReceipt(db.Model):
    """Goods or services received against a purchase order (GRN)."""
    __tablename__ = 'goods_receipts'

    id = Column(Integer, primary_key=True)
    grn_number = Column(String(20), unique=True, nullable=False)
    purchase_order_id = Column(Integer, ForeignKey('purchase_orders.id', name='fk_grn_po'), nullable=False)
    receipt_date = Column(Date, nullable=False)
    received_by = Column(Integer, ForeignKey('users.id', name='fk_grn_received_by'), nullable=False)
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    purchase_order = relationship("PurchaseOrder", backref="goods_receipts")
    lines = relationship("GoodsReceiptLine", back_populates="receipt", cascade="all, delete-orphan")


class GoodsReceiptLine(db.Model):
    __tablename__ = 'goods_receipt_lines'

    id = Column(Integer, primary_key=True)
    receipt_id = Column(Integer, ForeignKey('goods_receipts.id', name='fk_grnl_receipt'), nullable=False)
    po_line_id = Column(Integer, ForeignKey('purchase_order_lines.id', name='fk_grnl_po_line'), nullable=False)
    quantity_received = Column(Numeric(10, 2), nullable=False)
    quantity_accepted = Column(Numeric(10, 2), nullable=False)
    notes = Column(String(200))

    receipt = relationship("GoodsReceipt", back_populates="lines")
    po_line = relationship("PurchaseOrderLine")


# ---------------------------------------------------------------------------
# Indexes (G30)
# ---------------------------------------------------------------------------
# Query-shaped indexes for the ledger, reports, workflow queues and audit trail.
sa.Index('ix_journal_entries_date_posted', JournalEntry.entry_date, JournalEntry.is_posted)
sa.Index('ix_journal_entries_status', JournalEntry.status)
sa.Index('ix_journal_entries_source', JournalEntry.source)
sa.Index('ix_journal_entries_reference_number', JournalEntry.reference_number)
sa.Index('ix_journal_entry_lines_account_entry', JournalEntryLine.account_id, JournalEntryLine.journal_entry_id)
sa.Index('ix_audit_logs_table_record', AuditLog.table_name, AuditLog.record_id)
sa.Index('ix_audit_logs_timestamp', AuditLog.timestamp)


def _index_foreign_keys(metadata):
    """Give every foreign key column an index unless one already starts with it.

    PostgreSQL does not index foreign keys by itself; without these, joins,
    "lines of this entry" lookups and deletes on the parent scan whole tables.
    Names are ix_<table>_<column>, shortened to PostgreSQL's 63 characters.
    """
    import hashlib
    for table in metadata.tables.values():
        leading = {next(iter(ix.columns)).name for ix in table.indexes if len(ix.columns)}
        leading |= {next(iter(uc.columns)).name for uc in table.constraints
                    if isinstance(uc, sa.UniqueConstraint) and len(uc.columns)}
        for column in table.columns:
            if not column.foreign_keys or column.primary_key or column.name in leading or column.unique:
                continue
            name = f'ix_{table.name}_{column.name}'
            if len(name) > 63:
                name = name[:54] + '_' + hashlib.sha1(name.encode()).hexdigest()[:8]
            sa.Index(name, column)
            leading.add(column.name)


_index_foreign_keys(db.Model.metadata)
