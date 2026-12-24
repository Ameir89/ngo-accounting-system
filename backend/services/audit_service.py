# Audit trail management
# backend/services/audit_service.py
import json
import logging
from datetime import date, datetime
from decimal import Decimal

from flask import has_request_context, request, g

from models import db, AuditLog

# Dedicated logger so security events can be routed separately (SIEM, file, syslog).
security_logger = logging.getLogger('ngo.security')


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def _dumps(values):
    return json.dumps(values, default=_json_default, ensure_ascii=False) if values else None


def log_audit_trail(table_name, record_id, action, old_values=None, new_values=None,
                    ip_address=None, user_id=None, commit=True):
    """Record an audit event.

    user_id: defaults to g.current_user. Pass it explicitly where no user is
        attached to the request yet (login, refresh, logout).
    commit: True (legacy behaviour) commits the audit row on its own. Pass
        commit=False to add the row to the caller's transaction so the change
        and its audit record are committed (or rolled back) together; use this
        for financial changes.

    Events without a known user (e.g. failed login for an unknown username)
    cannot be stored, because audit_logs.user_id is NOT NULL. They go to the
    security log instead.
    """
    if user_id is None and getattr(g, 'current_user', None) is not None:
        user_id = g.current_user.id

    remote_addr = ip_address
    user_agent = ''
    if has_request_context():
        remote_addr = remote_addr or request.remote_addr
        user_agent = request.headers.get('User-Agent', '')[:200]

    if not user_id:
        security_logger.warning(
            "Audit event without user: action=%s table=%s record=%s ip=%s details=%s",
            action, table_name, record_id, remote_addr, _dumps(new_values)
        )
        return

    audit_log = AuditLog(
        user_id=int(user_id),
        table_name=table_name,
        record_id=int(record_id or 0),
        action=action,
        old_values=_dumps(old_values),
        new_values=_dumps(new_values),
        ip_address=remote_addr,
        user_agent=user_agent,
    )
    db.session.add(audit_log)

    if commit:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            security_logger.exception("Failed to write audit log: action=%s table=%s record=%s",
                                      action, table_name, record_id)
