# backend/tasks.py
"""Scheduled jobs (G21). The schedule is in celery_app.BEAT_SCHEDULE.

Each job is a plain function (``run_*``) wrapped as a Celery task, so it can
also be run by hand: ``flask --app app shell`` then ``tasks.run_cleanup_auth_state()``.

All jobs are idempotent:
- depreciation charges an asset at most once per month (unique constraint);
- the backup writes a new timestamped file and prunes by age;
- the backup check and the restore drill only read the backups (the drill
  writes to its own, dedicated database);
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
    """Consistent backup (snapshot dump + attachments + manifest), see backup_service."""
    from services.backup_service import create_backup
    manifest = create_backup(upload_folder=current_app.config.get('UPLOAD_FOLDER'))
    return {'file': manifest['database']['file'], 'size_bytes': manifest['database']['size_bytes'],
            'uploads': manifest['uploads']['file_count'], 'removed_old': manifest['removed_old']}


def _alert(subject, body):
    """Log an operational alert and e-mail it when mail is configured."""
    logger.error('%s: %s', subject, body)
    try:
        return _send_mail(subject, body)
    except (OSError, smtplib.SMTPException):
        logger.exception('Alert e-mail failed')
        return False


def run_verify_backups():
    """The newest backup is younger than the RPO limit and its files are intact."""
    from services.restore_service import backup_health
    health = backup_health(max_age_hours=current_app.config.get('BACKUP_MAX_AGE_HOURS', 26))
    if not health['ok']:
        _alert('Backup check failed', '\n'.join(health['problems']))
    return health


def run_restore_drill():
    """Restore the newest backup into RESTORE_DRILL_DATABASE_URL and verify it.

    The drill database is emptied first, so it must be a database used for
    nothing else; the job refuses to run against DATABASE_URL.
    """
    from services.restore_drill import run_drill
    target = current_app.config.get('RESTORE_DRILL_DATABASE_URL')
    if not target:
        return {'skipped': 'RESTORE_DRILL_DATABASE_URL is not set'}
    try:
        report = run_drill(target, current_app.config['SQLALCHEMY_DATABASE_URI'], make_new_backup=False)
    except Exception as error:
        _alert('Restore drill failed', f'{error.__class__.__name__}: {error}')
        raise
    if not report['ok']:
        _alert('Restore drill failed', '\n'.join(report['problems']))
    return report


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


@shared_task(name='tasks.verify_backups')
def verify_backups():
    return _tracked('verify_backups', run_verify_backups)


@shared_task(name='tasks.restore_drill')
def restore_drill():
    return _tracked('restore_drill', run_restore_drill)


@shared_task(name='tasks.cleanup_auth_state')
def cleanup_auth_state():
    return _tracked('cleanup_auth_state', run_cleanup_auth_state)


@shared_task(name='tasks.grant_expiry_alerts')
def grant_expiry_alerts():
    return _tracked('grant_expiry_alerts', run_grant_expiry_alerts)
