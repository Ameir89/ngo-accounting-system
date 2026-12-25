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
    
    # Relationships
    depreciation_entries = relationship("DepreciationEntry", back_populates="asset")
    
    @hybrid_property
    def annual_depreciation(self):
        return (self.purchase_cost - self.salvage_value) / self.useful_life_years
    
    @hybrid_property
    def net_book_value(self):
        return self.purchase_cost - self.accumulated_depreciation

class DepreciationEntry(db.Model):
    __tablename__ = 'depreciation_entries'
    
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
    action = Column(String(20), nullable=False)  # INSERT, UPDATE, DELETE
    old_values = Column(Text)  # JSON string of old values
    new_values = Column(Text)  # JSON string of new values
    timestamp = Column(DateTime, default=datetime.utcnow)
    ip_address = Column(String(45))
    user_agent = Column(String(200))
    
    # Relationships
    user = relationship("User", back_populates="audit_logs")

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
