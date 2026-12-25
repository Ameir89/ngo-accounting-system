# backend/tasks.py
"""Scheduled jobs (G21). The schedule is in celery_app.BEAT_SCHEDULE.

Each job is a plain function (``run_*``) wrapped as a Celery task, so it can
also be run by hand: ``flask --app app shell`` then ``tasks.run_cleanup_auth_state()``.

All jobs are idempotent:
- depreciation charges an asset at most once per month (unique constraint);
- the backup writes a new timestamped file and prunes by age;
- the auth cleanup only deletes rows that have already expired;
- a grant expiry alert is sent once per grant and threshold (recorded in the
  audit log, which these jobs never delete from).
"""
import json
import logging
import smtplib
from datetime import date, timedelta
from email.mime.text import MIMEText

from celery import shared_task
from flask import current_app

from models import db, AuditLog, Grant, GrantStatus, Role, User
from services.audit_service import log_audit_trail
from utils.observability import record_task

logger = logging.getLogger('ngo.tasks')

GRANT_ALERT_DAYS = (30, 7)


class TaskConfigurationError(RuntimeError):
    pass


def system_user():
    """The user scheduled jobs act as: SYSTEM_TASK_USERNAME, else the first active administrator."""
    username = current_app.config.get('SYSTEM_TASK_USERNAME')
    if username:
        user = User.query.filter_by(username=username, is_active=True).first()
        if user is None:
            raise TaskConfigurationError(f'SYSTEM_TASK_USERNAME {username!r} is not an active user')
        return user
    for user in User.query.join(Role).filter(User.is_active.is_(True)).order_by(User.id).all():
        try:
            if '*' in json.loads(user.role.permissions or '[]'):
                return user
        except ValueError:
            continue
    raise TaskConfigurationError('No active administrator to run scheduled jobs as; set SYSTEM_TASK_USERNAME')


def _tracked(name, func, *args, **kwargs):
    try:
        result = func(*args, **kwargs)
    except Exception:
        record_task(name, 'failure')
        logger.exception('Task %s failed', name)
        raise
    record_task(name, 'success')
    logger.info('Task %s finished: %s', name, result)
    return result


# --------------------------------------------------------------------------- jobs
def run_monthly_depreciation(period=None):
    """Charge depreciation for `period` (YYYY-MM), default the month that just ended."""
    from services import depreciation_service as depreciation
    period_end = depreciation.parse_period(period) if period else depreciation.previous_month_end()
    return depreciation.run(period_end, system_user())


def run_daily_backup():
    from services.backup_service import run_database_backup
    result = run_database_backup()
    return {'file': result.get('file'), 'removed_old': result.get('removed_old')}


def run_cleanup_auth_state():
    from services.session_service import purge_expired_auth_state
    from services.token_service import purge_expired_tokens
    return {'auth_rows': purge_expired_auth_state(), 'revoked_tokens': purge_expired_tokens()}


def _alert_already_sent(grant, days):
    marker = f'"threshold": {days}'
    return db.session.query(AuditLog.id).filter(
        AuditLog.table_name == 'grants', AuditLog.record_id == grant.id,
        AuditLog.action == 'GRANT_EXPIRY_ALERT', AuditLog.new_values.contains(marker)
    ).first() is not None


def _send_mail(subject, body):
    config = current_app.config
    recipient = config.get('ORG_EMAIL') or config.get('MAIL_USERNAME')
    if not (config.get('MAIL_SERVER') and config.get('MAIL_USERNAME') and recipient):
        return False
    message = MIMEText(body, 'plain', 'utf-8')
    message['Subject'] = subject
    message['From'] = config['MAIL_USERNAME']
    message['To'] = recipient
    with smtplib.SMTP(config['MAIL_SERVER'], config.get('MAIL_PORT', 587), timeout=30) as server:
        if config.get('MAIL_USE_TLS', True):
            server.starttls()
        server.login(config['MAIL_USERNAME'], config.get('MAIL_PASSWORD') or '')
        server.sendmail(config['MAIL_USERNAME'], [recipient], message.as_string())
    return True


def run_grant_expiry_alerts(today=None):
    """Alert once per grant when it is 30 and 7 days from its end date."""
    today = today or date.today()
    user = system_user()
    horizon = today + timedelta(days=max(GRANT_ALERT_DAYS))
    grants = Grant.query.filter(Grant.status == GrantStatus.ACTIVE, Grant.end_date >= today,
                                Grant.end_date <= horizon).order_by(Grant.end_date).all()
    due = []
    for grant in grants:
        days_left = (grant.end_date - today).days
        threshold = min(d for d in GRANT_ALERT_DAYS if days_left <= d)
        if _alert_already_sent(grant, threshold):
            continue
        due.append((grant, days_left, threshold))
    if not due:
        return {'alerts': 0, 'emailed': False}

    lines = [f'- {g.grant_number} {g.title or ""} ends {g.end_date.isoformat()} ({left} days)'
             for g, left, _ in due]
    try:
        emailed = _send_mail(f'{len(due)} grant(s) ending soon', 'Grants ending soon:\n\n' + '\n'.join(lines))
    except (OSError, smtplib.SMTPException):
        logger.exception('Grant expiry e-mail failed; the alert stays visible in the audit log')
        emailed = False
    for grant, days_left, threshold in due:
        log_audit_trail('grants', grant.id, 'GRANT_EXPIRY_ALERT',
                        new_values={'threshold': threshold, 'days_left': days_left,
                                    'end_date': grant.end_date.isoformat(), 'emailed': emailed},
                        user_id=user.id, commit=False)
    db.session.commit()
    return {'alerts': len(due), 'emailed': emailed}


# --------------------------------------------------------------------------- Celery tasks
@shared_task(name='tasks.monthly_depreciation', autoretry_for=(OSError,), retry_backoff=True, max_retries=3)
def monthly_depreciation(period=None):
    return _tracked('monthly_depreciation', run_monthly_depreciation, period)


@shared_task(name='tasks.daily_backup', autoretry_for=(OSError,), retry_backoff=True, max_retries=2)
def daily_backup():
    return _tracked('daily_backup', run_daily_backup)


@shared_task(name='tasks.cleanup_auth_state')
def cleanup_auth_state():
    return _tracked('cleanup_auth_state', run_cleanup_auth_state)


@shared_task(name='tasks.grant_expiry_alerts')
def grant_expiry_alerts():
    return _tracked('grant_expiry_alerts', run_grant_expiry_alerts)
