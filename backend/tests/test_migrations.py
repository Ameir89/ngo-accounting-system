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
