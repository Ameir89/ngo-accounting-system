# backend/tests/test_migrations.py
"""G08: the Alembic revisions build exactly the schema the models describe,
can be rolled back, and adopt a database created earlier by db.create_all().

Uses a SQLite file by default. Set MIGRATION_TEST_DATABASE_URL to an empty
PostgreSQL database to run the same checks there (CI does).
"""
import os

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect, text

import database_setup
from models import db

AUTH_STATE_TABLES = {'token_blocklist', 'user_token_revocations', 'user_sessions',
                     'login_attempts', 'ip_lockouts', 'password_reset_tokens'}


@pytest.fixture
def setup_app(tmp_path):
    url = os.environ.get('MIGRATION_TEST_DATABASE_URL') or f"sqlite:///{(tmp_path / 'mig.db').as_posix()}"
    app = database_setup.create_app(url)
    with app.app_context():
        _drop_everything()
        yield app
        _drop_everything()
        db.session.remove()
        db.engine.dispose()


def _drop_everything():
    db.session.remove()
    db.drop_all()
    with db.engine.begin() as connection:
        connection.execute(text('DROP TABLE IF EXISTS alembic_version'))


def _tables():
    return set(inspect(db.engine).get_table_names())


def _model_tables():
    return {table.name for table in db.metadata.sorted_tables}


def _head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config()
    config.set_main_option('script_location', database_setup.MIGRATIONS_DIR)
    return ScriptDirectory.from_config(config).get_current_head()


def _revision():
    with db.engine.connect() as connection:
        return connection.execute(text('SELECT version_num FROM alembic_version')).scalar()


def test_upgrade_builds_model_schema(setup_app):
    upgrade(directory=database_setup.MIGRATIONS_DIR)
    assert _tables() == _model_tables() | {'alembic_version'}
    assert database_setup.schema_drift() == []


def test_downgrade_and_upgrade_again(setup_app):
    upgrade(directory=database_setup.MIGRATIONS_DIR)
    downgrade(directory=database_setup.MIGRATIONS_DIR, revision='base')
    assert _tables() == {'alembic_version'}
    upgrade(directory=database_setup.MIGRATIONS_DIR)  # e.g. PostgreSQL enum types must be gone
    assert database_setup.schema_drift() == []


def test_status_reports_pending_revisions_for_rollback(setup_app):
    """`database_setup.py status`: what a deploy or a rollback checks first."""
    head = _head()
    assert database_setup.migration_status()['current'] is None
    upgrade(directory=database_setup.MIGRATIONS_DIR)
    status = database_setup.migration_status()
    assert status == {'current': head, 'head': head, 'pending': [], 'unknown_revision': False, 'drift': []}

    # One-step schema rollback (the release before), then forward again
    downgrade(directory=database_setup.MIGRATIONS_DIR, revision='-1')
    status = database_setup.migration_status()
    assert status['pending'] == [head] and status['drift'] is None
    upgrade(directory=database_setup.MIGRATIONS_DIR)

    # A database newer than the code (code rolled back without the schema)
    with db.engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    assert database_setup.migration_status()['unknown_revision'] is True


def test_adopts_database_created_with_create_all(setup_app):
    # A pre-migration database as db.create_all() built it before Phase 2: the
    # baseline schema without the auth-state tables and without alembic_version.
    upgrade(directory=database_setup.MIGRATIONS_DIR, revision=database_setup.BASELINE_REVISION)
    with db.engine.begin() as connection:
        connection.execute(text('DROP TABLE alembic_version'))
        for table in AUTH_STATE_TABLES:
            connection.execute(text(f'DROP TABLE {table}'))
    assert not AUTH_STATE_TABLES & _tables()
    with db.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO currencies (code, name, symbol, is_base_currency, is_active) "
            "VALUES ('USD', 'US Dollar', '$', true, true)"))

    drift = database_setup.migrate_database()

    assert drift == []
    assert _revision() == _head()  # stamped at the baseline, then upgraded
    assert AUTH_STATE_TABLES <= _tables()
    with db.engine.connect() as connection:  # existing data untouched
        assert connection.execute(text('SELECT code FROM currencies')).scalars().all() == ['USD']


def test_upgrade_is_idempotent(setup_app):
    assert database_setup.migrate_database() == []
    assert _revision() == _head()
    assert database_setup.migrate_database() == []
    assert _revision() == _head()


def test_0003_backfills_existing_books(setup_app):
    """Posted history keeps its meaning after the Phase 3 upgrade (G03/G12/G16)."""
    upgrade(directory=database_setup.MIGRATIONS_DIR, revision='0002')
    with db.engine.begin() as c:
        c.execute(text("INSERT INTO currencies (id, code, name, is_base_currency, is_active) "
                       "VALUES (1, 'USD', 'US Dollar', true, true), (2, 'EUR', 'Euro', false, true)"))
        c.execute(text("INSERT INTO roles (id, name, permissions) VALUES (1, 'Administrator', '[\"*\"]')"))
        c.execute(text("INSERT INTO users (id, username, email, password, first_name, last_name, role_id) "
                       "VALUES (1, 'admin', 'a@x.org', 'x', 'A', 'B', 1)"))
        # No explicit account ids: the migration inserts accounts and needs the sequence intact
        c.execute(text("INSERT INTO accounts (code, name, account_type, level) VALUES "
                       "('1111', 'Bank', 'ASSET', 0), ('1220', 'Accumulated Depreciation', 'ASSET', 0), "
                       "('5500', 'Depreciation Expense', 'EXPENSE', 0)"))
        ids = dict(c.execute(text("SELECT code, id FROM accounts")).all())
        bank, accumulated, expense = ids['1111'], ids['1220'], ids['5500']
        c.execute(text(
            "INSERT INTO journal_entries (id, entry_number, entry_date, description, entry_type, reference_number, "
            "total_debit, total_credit, currency_id, exchange_rate, is_posted, created_by) VALUES "
            "(1, 'JE1', '2026-01-31', 'eur entry', 'MANUAL', NULL, 10.01, 10.01, 2, 1.333333, true, 1), "
            "(2, 'JE2', '2026-02-01', 'reversal', 'MANUAL', 'REV:JE1', 10.01, 10.01, 2, 1.333333, true, 1), "
            "(3, 'JE3', '2026-02-02', 'draft', 'MANUAL', NULL, 5, 5, 1, 1, false, 1)"))
        c.execute(text(
            "INSERT INTO journal_entry_lines (journal_entry_id, account_id, debit_amount, credit_amount, line_number) "
            f"VALUES (1, {expense}, 10.01, 0, 1), (1, {accumulated}, 0, 10.01, 2), "
            f"(2, {accumulated}, 10.01, 0, 1), (2, {expense}, 0, 10.01, 2), "
            f"(3, {expense}, 5, 0, 1), (3, {bank}, 0, 5, 2)"))

    upgrade(directory=database_setup.MIGRATIONS_DIR)

    with db.engine.connect() as c:
        statuses = dict(c.execute(text("SELECT entry_number, status FROM journal_entries")).all())
        assert statuses == {'JE1': 'posted', 'JE2': 'posted', 'JE3': 'draft'}
        sources = dict(c.execute(text("SELECT entry_number, source FROM journal_entries")).all())
        assert sources['JE2'] == 'reversal' and sources['JE1'] == 'manual'
        base = c.execute(text("SELECT base_debit, base_credit FROM journal_entry_lines "
                              "WHERE journal_entry_id = 1 ORDER BY line_number")).all()
        assert [(float(d), float(cr)) for d, cr in base] == [(13.35, 0.0), (0.0, 13.35)]
        assert c.execute(text("SELECT is_contra FROM accounts WHERE code = '1220'")).scalar() in (True, 1)
        assert c.execute(text("SELECT is_contra FROM accounts WHERE code = '1111'")).scalar() in (False, 0)
        assert set(c.execute(text("SELECT code FROM accounts")).scalars()) >= {'4400', '5600'}
    assert database_setup.schema_drift() == []


def test_0005_adds_restriction_accounts_and_keeps_existing_users_unscoped(setup_app):
    """Phase 4: release / refund accounts appear under existing headers; users
    keep an organization-wide data scope after 0006."""
    upgrade(directory=database_setup.MIGRATIONS_DIR, revision='0004')
    with db.engine.begin() as c:
        c.execute(text("INSERT INTO accounts (code, name, account_type, level) VALUES "
                       "('2100', 'Current Liabilities', 'LIABILITY', 1), ('4000', 'REVENUE', 'REVENUE', 0), "
                       "('4910', 'Taken code', 'REVENUE', 1)"))
        c.execute(text("INSERT INTO roles (id, name, permissions) VALUES (1, 'Administrator', '[\"*\"]')"))
        c.execute(text("INSERT INTO users (id, username, email, password, first_name, last_name, role_id) "
                       "VALUES (1, 'admin', 'a@x.org', 'x', 'A', 'B', 1)"))

    upgrade(directory=database_setup.MIGRATIONS_DIR)

    with db.engine.connect() as c:
        rows = {code: (name, parent, postable, restricted) for code, name, parent, postable, restricted in c.execute(
            text("SELECT code, name, parent_id, is_postable, donor_restricted FROM accounts")).all()}
        ids = dict(c.execute(text("SELECT code, id FROM accounts")).all())
        assert rows['2130'][1] == ids['2100']
        assert rows['4900'][1] == ids['4000'] and rows['4900'][2] in (False, 0)
        assert rows['4910'][0] == 'Taken code'  # an existing code is never overwritten
        assert rows['4920'][1] == ids['4900'] and rows['4920'][3] in (False, 0)
        assert c.execute(text("SELECT data_scope FROM users WHERE id = 1")).scalar() == 'all'
    assert database_setup.schema_drift() == []


def test_0007_0008_keep_existing_users_roles_and_audit_rows(setup_app):
    """Phase 5: existing users start without 2FA, roles do not require it,
    long audit actions fit, and the report indexes exist."""
    upgrade(directory=database_setup.MIGRATIONS_DIR, revision='0006')
    with db.engine.begin() as c:
        c.execute(text("INSERT INTO roles (id, name, permissions) VALUES (1, 'Administrator', '[\"*\"]')"))
        c.execute(text("INSERT INTO users (id, username, email, password, first_name, last_name, role_id) "
                       "VALUES (1, 'admin', 'a@x.org', 'x', 'A', 'B', 1)"))
        c.execute(text("INSERT INTO audit_logs (user_id, table_name, record_id, action) "
                       "VALUES (1, 'users', 1, 'LOGIN_SUCCESS')"))

    upgrade(directory=database_setup.MIGRATIONS_DIR)

    with db.engine.begin() as c:
        assert c.execute(text("SELECT two_factor_enabled FROM users WHERE id = 1")).scalar() in (False, 0)
        assert c.execute(text("SELECT require_two_factor FROM roles WHERE id = 1")).scalar() in (False, 0)
        c.execute(text("INSERT INTO audit_logs (user_id, table_name, record_id, action) "
                       "VALUES (1, 'users', 1, 'PASSWORD_RESET_REQUESTED')"))
        assert c.execute(text("SELECT count(*) FROM audit_logs")).scalar() == 2
    inspector = inspect(db.engine)
    entry_indexes = {ix['name'] for ix in inspector.get_indexes('journal_entries')}
    assert 'ix_journal_entries_date_posted' in entry_indexes
    line_indexes = {ix['name'] for ix in inspector.get_indexes('journal_entry_lines')}
    assert {'ix_journal_entry_lines_account_entry', 'ix_journal_entry_lines_journal_entry_id'} <= line_indexes
    assert database_setup.schema_drift() == []
