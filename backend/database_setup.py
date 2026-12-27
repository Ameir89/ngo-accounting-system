# Database initialization
# backend/database_setup.py

import sys
import os
from flask import Flask
from flask_migrate import Migrate, upgrade as alembic_upgrade, stamp as alembic_stamp, downgrade as alembic_downgrade
from sqlalchemy import text, inspect
from sqlalchemy.engine import make_url
from models import db, Role, User, Currency, Account, AccountType, OrganizationSettings
from werkzeug.security import generate_password_hash
from datetime import date
from dotenv import load_dotenv
import secrets
import string
from utils.validators import validate_password
from utils.permissions import DEFAULT_ROLES, role_permissions_json


MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'migrations')
# The revision that matches the schema db.create_all() produced before migrations
# existed (plus new tables, which adoption creates).
BASELINE_REVISION = '0001'
# Tables created by the baseline revision. Tables added later come from their own revision.
BASELINE_TABLES = {
    'accounts', 'cost_centers', 'currencies', 'donors', 'fixed_assets', 'ip_lockouts', 'login_attempts',
    'roles', 'suppliers', 'exchange_rates', 'organization_settings', 'projects', 'purchase_orders',
    'supplier_invoices', 'users', 'audit_logs', 'budgets', 'grants', 'journal_entries',
    'password_reset_tokens', 'payments', 'purchase_order_lines', 'token_blocklist', 'user_sessions',
    'user_token_revocations', 'budget_lines', 'depreciation_entries', 'journal_entry_lines',
}
# Baseline tables that later revisions alter: they cannot be recreated from the
# current models during adoption (the later revision would add columns twice).
ALTERED_AFTER_BASELINE = {'accounts', 'audit_logs', 'budgets', 'depreciation_entries', 'fixed_assets',
                          'grants', 'journal_entries', 'journal_entry_lines',
                          'organization_settings', 'payments', 'projects', 'purchase_order_lines',
                          'purchase_orders', 'roles', 'supplier_invoices', 'users'}


def create_app(database_url=None):
    """Create Flask app for database setup"""
    app = Flask(__name__)
    load_dotenv()
    # Schema changes run as the owner of the tables. With a least-privilege
    # application role (Phase 7), DATABASE_OWNER_URL is the owner's URL and
    # DATABASE_URL the application's; otherwise both are DATABASE_URL.
    database_url = database_url or os.environ.get('DATABASE_OWNER_URL') or os.environ.get('DATABASE_URL')

    if not database_url:
        raise ValueError("DATABASE_URL environment variable not set!")

    # Never print the password
    print(f"Using database: {make_url(database_url).render_as_string(hide_password=True)}")
    
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    db.init_app(app)
    Migrate(app, db, directory=MIGRATIONS_DIR, compare_type=True, render_as_batch=True)
    return app


def schema_drift():
    """Differences between the models and the database (empty list = in sync)."""
    from alembic.migration import MigrationContext
    from alembic.autogenerate import compare_metadata
    with db.engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={'compare_type': True})
        return compare_metadata(context, db.metadata)


def migration_status():
    """Current and head Alembic revisions, pending revisions and drift (for deploys and rollbacks)."""
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.script import ScriptDirectory
    config = Config(os.path.join(MIGRATIONS_DIR, 'alembic.ini'))
    config.set_main_option('script_location', MIGRATIONS_DIR)
    script = ScriptDirectory.from_config(config)
    head = script.get_current_head()
    with db.engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
    known = {rev.revision for rev in script.walk_revisions()}
    unknown = current is not None and current not in known
    pending = [rev.revision for rev in script.iterate_revisions(head, current)]         if current != head and not unknown else []
    return {
        'current': current,
        'head': head,
        'pending': list(reversed(pending)),
        # A database newer than this code (after a code-only rollback, for instance)
        'unknown_revision': unknown,
        'drift': [str(item) for item in schema_drift()] if current == head else None,
    }


def migrate_database():
    """Bring the schema to the latest Alembic revision.

    A database built with db.create_all() before migrations existed has tables
    but no alembic_version: its missing baseline tables are created, it is
    stamped with the baseline revision, and later revisions are applied. Existing tables
    and data are not modified.
    """
    existing = set(inspect(db.engine).get_table_names())
    if existing and 'alembic_version' not in existing:
        missing = [table for table in db.metadata.sorted_tables
                   if table.name in BASELINE_TABLES and table.name not in existing]
        blocked = sorted(t.name for t in missing if t.name in ALTERED_AFTER_BASELINE)
        if blocked:
            raise RuntimeError(f"Cannot adopt this database: core table(s) {', '.join(blocked)} are missing. "
                               "Restore them from a backup or start from an empty database.")
        print(f"Adopting existing database: creating {len(missing)} missing table(s) "
              f"and stamping revision {BASELINE_REVISION}...")
        db.metadata.create_all(db.engine, tables=missing)
        alembic_stamp(directory=MIGRATIONS_DIR, revision=BASELINE_REVISION)
    print("Applying migrations...")
    alembic_upgrade(directory=MIGRATIONS_DIR)

    drift = schema_drift()
    if drift:
        print("WARNING: the database schema differs from the models:")
        for difference in drift:
            print(f"  {difference}")
    else:
        print("Database schema is up to date.")
    return drift



def create_default_roles():
    """Create default user roles"""
    print("Creating default roles...")
    
    for role_data in DEFAULT_ROLES:
        if not Role.query.filter_by(name=role_data['name']).first():
            db.session.add(Role(
                name=role_data['name'],
                description=role_data['description'],
                permissions=role_permissions_json(role_data),
            ))
    
    db.session.commit()
    print("Default roles created successfully!")

def sync_default_roles():
    """Update the permissions of the default roles in an existing database.

    Only roles named in DEFAULT_ROLES are touched; custom roles are left as they are.
    """
    print("Synchronising default role permissions...")
    for role_data in DEFAULT_ROLES:
        role = Role.query.filter_by(name=role_data['name']).first()
        new_permissions = role_permissions_json(role_data)
        if not role:
            db.session.add(Role(name=role_data['name'], description=role_data['description'],
                                permissions=new_permissions))
            print(f"  created  {role_data['name']}")
        elif role.permissions != new_permissions:
            role.permissions = new_permissions
            role.description = role_data['description']
            print(f"  updated  {role_data['name']}")
        else:
            print(f"  ok       {role_data['name']}")
    db.session.commit()
    print("Default roles synchronised.")

def create_admin_user():
    """Create default admin user"""
    print("Creating admin user...")
    
    admin_role = Role.query.filter_by(name='Administrator').first()
    if not admin_role:
        print("Error: Administrator role not found!")
        return
    
    if not User.query.filter_by(username='admin').first():
        password = os.environ.get('ADMIN_PASSWORD')
        generated = False
        if password:
            if len(password) < 12 or not validate_password(password):
                print("Error: ADMIN_PASSWORD must be at least 12 characters and contain upper- and "
                      "lower-case letters, a digit and a special character.")
                sys.exit(1)
        else:
            password = _generate_admin_password()
            generated = True

        admin_user = User(
            username='admin',
            email=os.environ.get('ADMIN_EMAIL', 'admin@ngo.org'),
            password=generate_password_hash(password),
            first_name='System',
            last_name='Administrator',
            role_id=admin_role.id,
            language='en',
            # A generated password was printed on the console: replace it at first login
            must_change_password=generated,
        )
        db.session.add(admin_user)
        db.session.commit()
        print("Admin user created successfully!")
        print("Username: admin")
        if generated:
            # Shown once, never stored in plain text. Change it after the first login.
            print(f"Generated password (shown only once; it must be changed at first login): {password}")
        else:
            print("Password: taken from ADMIN_PASSWORD")
    else:
        print("Admin user already exists!")


def _generate_admin_password(length=20):
    """Random password that satisfies validate_password()."""
    alphabet = string.ascii_letters + string.digits + '!@#$%^&*'
    while True:
        candidate = ''.join(secrets.choice(alphabet) for _ in range(length))
        if validate_password(candidate):
            return candidate

def create_default_currencies():
    """Create default currencies"""
    print("Creating default currencies...")
    
    currencies_data = [
        {'code': 'USD', 'name': 'US Dollar', 'symbol': '$', 'is_base_currency': True},
        {'code': 'EUR', 'name': 'Euro', 'symbol': '€'},
        {'code': 'GBP', 'name': 'British Pound', 'symbol': '£'},
        {'code': 'AED', 'name': 'UAE Dirham', 'symbol': 'د.إ'},
        {'code': 'SAR', 'name': 'Saudi Riyal', 'symbol': 'ر.س'},
        {'code': 'JOD', 'name': 'Jordanian Dinar', 'symbol': 'د.ا'},
    ]
    
    for currency_data in currencies_data:
        if not Currency.query.filter_by(code=currency_data['code']).first():
            currency = Currency(**currency_data)
            db.session.add(currency)
    
    db.session.commit()
    print("Default currencies created successfully!")

def create_chart_of_accounts():
    """Create standard NGO chart of accounts"""
    print("Creating chart of accounts...")
    
    accounts_data = [
        # Assets
        {'code': '1000', 'name': 'ASSETS', 'name_ar': 'الأصول', 'account_type': AccountType.ASSET, 'level': 0},
        {'code': '1100', 'name': 'Current Assets', 'name_ar': 'الأصول المتداولة', 'account_type': AccountType.ASSET, 'parent_code': '1000', 'level': 1},
        {'code': '1110', 'name': 'Cash and Cash Equivalents', 'name_ar': 'النقد وما في حكمه', 'account_type': AccountType.ASSET, 'parent_code': '1100', 'level': 2},
        {'code': '1111', 'name': 'Bank Account - Main Operating', 'name_ar': 'حساب البنك - التشغيل الرئيسي', 'account_type': AccountType.ASSET, 'parent_code': '1110', 'level': 3},
        {'code': '1112', 'name': 'Bank Account - Restricted Funds', 'name_ar': 'حساب البنك - الأموال المقيدة', 'account_type': AccountType.ASSET, 'parent_code': '1110', 'level': 3},
        {'code': '1120', 'name': 'Accounts Receivable', 'name_ar': 'الذمم المدينة', 'account_type': AccountType.ASSET, 'parent_code': '1100', 'level': 2},
        {'code': '1121', 'name': 'Grants Receivable', 'name_ar': 'المنح المستحقة', 'account_type': AccountType.ASSET, 'parent_code': '1120', 'level': 3},
        {'code': '1122', 'name': 'Donations Receivable', 'name_ar': 'التبرعات المستحقة', 'account_type': AccountType.ASSET, 'parent_code': '1120', 'level': 3},
        {'code': '1130', 'name': 'Staff Advances', 'name_ar': 'سلف الموظفين', 'account_type': AccountType.ASSET, 'parent_code': '1100', 'level': 2},
        
        # Fixed Assets
        {'code': '1200', 'name': 'Fixed Assets', 'name_ar': 'الأصول الثابتة', 'account_type': AccountType.ASSET, 'parent_code': '1000', 'level': 1},
        {'code': '1210', 'name': 'Property and Equipment', 'name_ar': 'الممتلكات والمعدات', 'account_type': AccountType.ASSET, 'parent_code': '1200', 'level': 2},
        {'code': '1211', 'name': 'Office Equipment', 'name_ar': 'معدات المكتب', 'account_type': AccountType.ASSET, 'parent_code': '1210', 'level': 3},
        {'code': '1212', 'name': 'Vehicles', 'name_ar': 'المركبات', 'account_type': AccountType.ASSET, 'parent_code': '1210', 'level': 3},
        {'code': '1220', 'name': 'Accumulated Depreciation', 'name_ar': 'مجمع الاستهلاك', 'account_type': AccountType.ASSET, 'parent_code': '1200', 'level': 2, 'is_contra': True},
        
        # Liabilities
        {'code': '2000', 'name': 'LIABILITIES', 'name_ar': 'الالتزامات', 'account_type': AccountType.LIABILITY, 'level': 0},
        {'code': '2100', 'name': 'Current Liabilities', 'name_ar': 'الالتزامات المتداولة', 'account_type': AccountType.LIABILITY, 'parent_code': '2000', 'level': 1},
        {'code': '2110', 'name': 'Accounts Payable', 'name_ar': 'الذمم الدائنة', 'account_type': AccountType.LIABILITY, 'parent_code': '2100', 'level': 2},
        {'code': '2120', 'name': 'Accrued Expenses', 'name_ar': 'المصروفات المستحقة', 'account_type': AccountType.LIABILITY, 'parent_code': '2100', 'level': 2},
        {'code': '2130', 'name': 'Refundable to Donors', 'name_ar': 'مبالغ مستحقة الرد للمانحين', 'account_type': AccountType.LIABILITY, 'parent_code': '2100', 'level': 2},
        
        # Equity/Net Assets
        {'code': '3000', 'name': 'NET ASSETS', 'name_ar': 'صافي الأصول', 'account_type': AccountType.EQUITY, 'level': 0},
        {'code': '3100', 'name': 'Unrestricted Net Assets', 'name_ar': 'صافي الأصول غير المقيدة', 'account_type': AccountType.EQUITY, 'parent_code': '3000', 'level': 1},
        {'code': '3200', 'name': 'Temporarily Restricted Net Assets', 'name_ar': 'صافي الأصول المقيدة مؤقتاً', 'account_type': AccountType.EQUITY, 'parent_code': '3000', 'level': 1},
        
        # Revenue
        {'code': '4000', 'name': 'REVENUE', 'name_ar': 'الإيرادات', 'account_type': AccountType.REVENUE, 'level': 0},
        {'code': '4100', 'name': 'Grant Revenue', 'name_ar': 'إيرادات المنح', 'account_type': AccountType.REVENUE, 'parent_code': '4000', 'level': 1, 'donor_restricted': True},
        {'code': '4200', 'name': 'Donation Revenue', 'name_ar': 'إيرادات التبرعات', 'account_type': AccountType.REVENUE, 'parent_code': '4000', 'level': 1},
        {'code': '4300', 'name': 'Service Revenue', 'name_ar': 'إيرادات الخدمات', 'account_type': AccountType.REVENUE, 'parent_code': '4000', 'level': 1},
        {'code': '4400', 'name': 'Foreign Exchange Gain', 'name_ar': 'أرباح فروق العملة', 'account_type': AccountType.REVENUE, 'parent_code': '4000', 'level': 1},
        {'code': '4900', 'name': 'Net Assets Released from Restrictions', 'name_ar': 'صافي الأصول المحررة من القيود', 'account_type': AccountType.REVENUE, 'parent_code': '4000', 'level': 1},
        {'code': '4910', 'name': 'Released from Restriction - With Donor Restrictions', 'name_ar': 'محرر من القيود - مقيد', 'account_type': AccountType.REVENUE, 'parent_code': '4900', 'level': 2, 'donor_restricted': True},
        {'code': '4920', 'name': 'Released from Restriction - Without Donor Restrictions', 'name_ar': 'محرر من القيود - غير مقيد', 'account_type': AccountType.REVENUE, 'parent_code': '4900', 'level': 2},
        
        # Expenses
        {'code': '5000', 'name': 'EXPENSES', 'name_ar': 'المصروفات', 'account_type': AccountType.EXPENSE, 'level': 0},
        {'code': '5100', 'name': 'Program Services', 'name_ar': 'خدمات البرامج', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1, 'functional_class': 'program'},
        {'code': '5110', 'name': 'Education Programs', 'name_ar': 'برامج التعليم', 'account_type': AccountType.EXPENSE, 'parent_code': '5100', 'level': 2},
        {'code': '5120', 'name': 'Health Programs', 'name_ar': 'برامج الصحة', 'account_type': AccountType.EXPENSE, 'parent_code': '5100', 'level': 2},
        {'code': '5200', 'name': 'Supporting Services', 'name_ar': 'الخدمات الداعمة', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1},
        {'code': '5210', 'name': 'Management and General', 'name_ar': 'الإدارة والعموم', 'account_type': AccountType.EXPENSE, 'parent_code': '5200', 'level': 2, 'functional_class': 'management_general'},
        {'code': '5220', 'name': 'Fundraising', 'name_ar': 'جمع التبرعات', 'account_type': AccountType.EXPENSE, 'parent_code': '5200', 'level': 2, 'functional_class': 'fundraising'},
        {'code': '5300', 'name': 'Personnel Costs', 'name_ar': 'تكاليف الموظفين', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1},
        {'code': '5310', 'name': 'Salaries and Wages', 'name_ar': 'الرواتب والأجور', 'account_type': AccountType.EXPENSE, 'parent_code': '5300', 'level': 2},
        {'code': '5320', 'name': 'Employee Benefits', 'name_ar': 'مزايا الموظفين', 'account_type': AccountType.EXPENSE, 'parent_code': '5300', 'level': 2},
        {'code': '5400', 'name': 'Operating Expenses', 'name_ar': 'المصروفات التشغيلية', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1},
        {'code': '5410', 'name': 'Office Supplies', 'name_ar': 'مستلزمات المكتب', 'account_type': AccountType.EXPENSE, 'parent_code': '5400', 'level': 2},
        {'code': '5420', 'name': 'Utilities', 'name_ar': 'المرافق', 'account_type': AccountType.EXPENSE, 'parent_code': '5400', 'level': 2},
        {'code': '5430', 'name': 'Communications', 'name_ar': 'الاتصالات', 'account_type': AccountType.EXPENSE, 'parent_code': '5400', 'level': 2},
        {'code': '5500', 'name': 'Depreciation Expense', 'name_ar': 'مصروف الاستهلاك', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1},
        {'code': '5600', 'name': 'Foreign Exchange Loss', 'name_ar': 'خسائر فروق العملة', 'account_type': AccountType.EXPENSE, 'parent_code': '5000', 'level': 1},
    ]
    
    # Header accounts (those that have sub-accounts) take no postings
    parent_codes = {a['parent_code'] for a in accounts_data if 'parent_code' in a}

    # Create accounts with proper parent relationships
    created_accounts = {}
    
    for account_data in accounts_data:
        if not Account.query.filter_by(code=account_data['code']).first():
            parent_id = None
            if 'parent_code' in account_data:
                parent_account = (created_accounts.get(account_data['parent_code'])
                                  or Account.query.filter_by(code=account_data['parent_code']).first())
                if parent_account:
                    parent_id = parent_account.id
            
            account = Account(
                code=account_data['code'],
                name=account_data['name'],
                name_ar=account_data['name_ar'],
                account_type=account_data['account_type'],
                parent_id=parent_id,
                level=account_data['level'],
                is_contra=account_data.get('is_contra', False),
                donor_restricted=account_data.get('donor_restricted', False),
                functional_class=account_data.get('functional_class'),
                is_postable=account_data['code'] not in parent_codes,
            )
            db.session.add(account)
            db.session.flush()  # Get the ID
            created_accounts[account_data['code']] = account
    
    db.session.commit()
    print("Chart of accounts created successfully!")

def create_organization_settings():
    """Create default organization settings"""
    print("Creating organization settings...")
    
    if not OrganizationSettings.query.first():
        base_currency = Currency.query.filter_by(is_base_currency=True).first()
        
        settings = OrganizationSettings(
            organization_name='Sample NGO Organization',
            organization_name_ar='منظمة خيرية نموذجية',
            address='123 Main Street, City, Country',
            phone='+1-234-567-8900',
            email='info@ngo.org',
            website='www.ngo.org',
            base_currency_id=base_currency.id if base_currency else 1,
            fiscal_year_start=date(2024, 1, 1),
            fiscal_year_end=date(2024, 12, 31),
            default_language='en'
        )
        db.session.add(settings)
        db.session.commit()
        print("Organization settings created successfully!")

APP_ROLE_PATTERN = r'^[a-z_][a-z0-9_]{0,62}$'


def grant_app_role(role):
    """Grant the application role what it needs and nothing more. Returns the
    number of statements run. PostgreSQL only."""
    import re
    if db.engine.dialect.name != 'postgresql':
        raise ValueError('grant-app-role needs PostgreSQL')
    if not re.match(APP_ROLE_PATTERN, role or ''):
        raise ValueError('role must be a plain lower-case PostgreSQL identifier')
    owner = db.session.execute(text('SELECT current_user')).scalar()
    if role == owner:
        raise ValueError('the application role must not be the owner running the migrations')
    exists = db.session.execute(text('SELECT rolsuper FROM pg_roles WHERE rolname = :r'), {'r': role}).first()
    if exists is None:
        raise ValueError(f'role {role} does not exist: create it first (scripts/db/least_privilege.sql)')
    if exists[0]:
        raise ValueError(f'role {role} is a superuser: it would bypass every restriction')
    database = db.session.execute(text('SELECT current_database()')).scalar()
    statements = [
        f'GRANT CONNECT ON DATABASE "{database}" TO {role}',
        f'GRANT USAGE ON SCHEMA public TO {role}',
        f'REVOKE CREATE ON SCHEMA public FROM {role}',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}',
        f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}',
        # Append-only audit log and a read-only migration history
        f'REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM {role}',
        f'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alembic_version FROM {role}',
        # Tables and sequences created by later migrations
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}',
    ]
    for statement in statements:
        db.session.execute(text(statement))
    db.session.commit()
    return len(statements)


def main():
    """Main setup function"""
    if len(sys.argv) > 1:
        command = sys.argv[1]
    else:
        command = 'create'
    
    app = create_app()
    
    with app.app_context():
        if command == 'create':
            migrate_database()
            create_default_currencies()
            create_default_roles()
            create_admin_user()
            create_chart_of_accounts()
            create_organization_settings()
            print("\nDatabase setup completed successfully!")
            print("\nYou can now start the application with:")
            print("python app.py")
        elif command == 'reset':
            # Deletes every table: never against production by accident
            if os.environ.get('FLASK_ENV') == 'production' and '--yes-delete-all-data' not in sys.argv:
                print("Refusing to reset a production database. Add --yes-delete-all-data if you really mean it.")
                sys.exit(2)
            print("Dropping all tables...")
            db.drop_all()
            db.session.execute(text('DROP TABLE IF EXISTS alembic_version'))
            db.session.commit()
            # Re-create in the same context (calling main() again would re-read
            # 'reset' from argv and loop forever).
            migrate_database()
            create_default_currencies()
            create_default_roles()
            create_admin_user()
            create_chart_of_accounts()
            create_organization_settings()
            print("Database reset completed successfully!")
        elif command == 'upgrade':
            drift = migrate_database()
            sys.exit(1 if drift else 0)
        elif command == 'check':
            drift = schema_drift()
            for difference in drift:
                print(f"  {difference}")
            print("Schema differs from the models." if drift else "Schema matches the models.")
            sys.exit(1 if drift else 0)
        elif command == 'status':
            import json
            status = migration_status()
            print(json.dumps(status, indent=2))
            sys.exit(0 if status['current'] == status['head'] and not status['drift'] else 1)
        elif command == 'backup':
            # Consistent backup (dump + attachments + manifest), e.g. before a deploy
            import json
            from services.backup_service import BackupError, create_backup
            try:
                manifest = create_backup(upload_folder=os.environ.get('UPLOAD_FOLDER') or
                                         os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads'))
            except BackupError as error:
                print(f"Backup failed: {error}")
                sys.exit(2)
            print(json.dumps({key: manifest[key] for key in ('manifest', 'created_at', 'alembic_revision',
                                                              'posted_base_debit', 'posted_base_credit')}, indent=2))
        elif command == 'downgrade':
            # Schema rollback to an earlier revision. Columns and tables added
            # after that revision are dropped with their data, so a backup is
            # required first (see docs/operations-runbook.md, "Rollback").
            if len(sys.argv) < 3 or '--confirm' not in sys.argv:
                print("Usage: python database_setup.py downgrade <revision> --confirm  "
                      "(take a backup first: python database_setup.py backup)")
                sys.exit(2)
            target = sys.argv[2]
            print(f"Downgrading from {migration_status()['current']} to {target}...")
            alembic_downgrade(directory=MIGRATIONS_DIR, revision=target)
            print(f"Database is now at revision {migration_status()['current']}.")
        elif command == 'rotate-2fa-key':
            # Re-encrypt every TOTP secret with TWO_FACTOR_ENCRYPTION_KEY; the old
            # key(s) must be in TWO_FACTOR_PREVIOUS_KEYS (see two_factor_service).
            from services.two_factor_service import rotate_secrets
            app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', '')
            app.config['TWO_FACTOR_ENCRYPTION_KEY'] = os.environ.get('TWO_FACTOR_ENCRYPTION_KEY')
            app.config['TWO_FACTOR_PREVIOUS_KEYS'] = os.environ.get('TWO_FACTOR_PREVIOUS_KEYS', '')
            if not app.config['TWO_FACTOR_ENCRYPTION_KEY']:
                print("Set TWO_FACTOR_ENCRYPTION_KEY to the new key first.")
                sys.exit(2)
            rotated, unreadable = rotate_secrets()
            db.session.commit()
            print(f"Re-encrypted {rotated} secret(s).")
            if unreadable:
                print(f"{unreadable} secret(s) could not be read with any configured key: "
                      "reset 2FA for those users.")
                sys.exit(1)
        elif command == 'grant-app-role':
            # Least-privilege application role (PostgreSQL): data access only,
            # no DDL, and the audit log is insert/select only. Run as the owner
            # after every upgrade (deploy-production.sh does it when
            # APP_DB_USER is set). Create the role itself once, see
            # scripts/db/least_privilege.sql.
            if len(sys.argv) < 3:
                print("Usage: python database_setup.py grant-app-role <role>")
                sys.exit(2)
            try:
                statements = grant_app_role(sys.argv[2])
            except ValueError as error:
                print(f"Refused: {error}")
                sys.exit(2)
            print(f"Applied {statements} grant statement(s) to {sys.argv[2]}.")
        elif command == 'sync-roles':
            migrate_database()
            sync_default_roles()
        elif command == 'cleanup':
            from services.token_service import purge_expired_tokens
            from services.session_service import purge_expired_auth_state
            removed = purge_expired_tokens() + purge_expired_auth_state()
            print(f"Removed {removed} expired authentication record(s).")
        else:
            print("Usage: python database_setup.py [create|upgrade|status|check|backup|downgrade <rev> --confirm|"
                  "reset|sync-roles|cleanup|rotate-2fa-key|grant-app-role <role>]")

if __name__ == '__main__':
    main()