# backend/utils/audit_guard.py
"""The audit log is append-only in the database, not only in the application
(Phase 7, security guide gap 9).

Migration 0009 installs the triggers on migrated databases. This module
installs the same triggers when the table is made by db.create_all() (tests,
first-time setup), so both paths behave alike.
"""
from sqlalchemy import DDL, event

PG_STATEMENTS = [
    """
    CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'audit_logs is append-only: % is not allowed', TG_OP
            USING ERRCODE = 'insufficient_privilege';
    END;
    $$ LANGUAGE plpgsql
    """,
    "CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()",
    "CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only()",
]
SQLITE_STATEMENTS = [
    "CREATE TRIGGER IF NOT EXISTS audit_logs_no_update BEFORE UPDATE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only: UPDATE is not allowed'); END",
    "CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete BEFORE DELETE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only: DELETE is not allowed'); END",
]


def install(table):
    """Attach the triggers to the audit_logs Table's after_create event."""
    for statement in PG_STATEMENTS:
        event.listen(table, 'after_create', DDL(statement).execute_if(dialect='postgresql'))
    for statement in SQLITE_STATEMENTS:
        event.listen(table, 'after_create', DDL(statement).execute_if(dialect='sqlite'))
