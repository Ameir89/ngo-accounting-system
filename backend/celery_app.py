# backend/celery_app.py
"""Celery application for scheduled and background jobs (G21).

Worker:  celery -A celery_app.celery worker --loglevel=info
Beat:    celery -A celery_app.celery beat --loglevel=info
(run from backend/, the folder that holds app.py)

Every task runs inside a Flask app context, so it uses the same models,
configuration and services as the API. Tasks are written to be idempotent:
a retried or duplicated run does no harm (see tasks.py).

Without CELERY_BROKER_URL / REDIS_URL, or with CELERY_TASK_ALWAYS_EAGER=true
(the test configuration), tasks run inline in the calling process.
"""
import os

from celery import Celery, Task
from celery.schedules import crontab

def _backup_schedule():
    hours = int(os.environ.get('BACKUP_INTERVAL_HOURS', '24'))
    if hours >= 24:
        return crontab(minute=30, hour=1)
    if hours < 1 or 24 % hours:
        raise ValueError('BACKUP_INTERVAL_HOURS must divide 24 (1, 2, 3, 4, 6, 8, 12) or be 24')
    return crontab(minute=30, hour=f'*/{hours}')


# Schedules are in UTC. Depreciation runs early on the 1st for the month
# that just ended; nothing here deletes audit logs (they are append-only).
BEAT_SCHEDULE = {
    'monthly-depreciation': {
        'task': 'tasks.monthly_depreciation',
        'schedule': crontab(minute=0, hour=2, day_of_month=1),
    },
    # Backups every BACKUP_INTERVAL_HOURS (default 24, at 01:30): this sets the
    # RPO. The check runs at 07:00 and alerts when the newest backup is older
    # than BACKUP_MAX_AGE_HOURS or damaged. The restore drill (Sundays 03:00)
    # runs only when RESTORE_DRILL_DATABASE_URL is set.
    'daily-backup': {
        'task': 'tasks.daily_backup',
        'schedule': _backup_schedule(),
    },
    'verify-backups': {
        'task': 'tasks.verify_backups',
        'schedule': crontab(minute=0, hour=7),
    },
    'weekly-restore-drill': {
        'task': 'tasks.restore_drill',
        'schedule': crontab(minute=0, hour=3, day_of_week='sun'),
    },
    'auth-state-cleanup': {
        'task': 'tasks.cleanup_auth_state',
        'schedule': crontab(minute=15),  # hourly
    },
    'grant-expiry-alerts': {
        'task': 'tasks.grant_expiry_alerts',
        'schedule': crontab(minute=0, hour=6),
    },
}


def make_celery(flask_app=None):
    if flask_app is None:
        from app import create_app
        flask_app = create_app(os.environ.get('FLASK_ENV', 'production'))

    broker = flask_app.config.get('CELERY_BROKER_URL')
    eager = flask_app.config.get('CELERY_TASK_ALWAYS_EAGER') or not broker

    class FlaskTask(Task):
        def __call__(self, *args, **kwargs):
            with flask_app.app_context():
                return self.run(*args, **kwargs)

    celery_app = Celery(flask_app.import_name, task_cls=FlaskTask)
    celery_app.conf.update(
        broker_url=broker or 'memory://',
        result_backend=flask_app.config.get('CELERY_RESULT_BACKEND'),
        task_always_eager=eager,
        task_eager_propagates=True,
        timezone='UTC',
        enable_utc=True,
        task_acks_late=True,            # a crashed worker's task is redelivered...
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,   # ...so tasks must be (and are) idempotent
        task_time_limit=60 * 60,
        task_soft_time_limit=55 * 60,
        beat_schedule=BEAT_SCHEDULE,
        imports=('tasks',),
    )
    celery_app.flask_app = flask_app
    flask_app.extensions['celery'] = celery_app
    return celery_app


def __getattr__(name):
    # `celery -A celery_app.celery` builds the app on first access, so importing
    # this module (e.g. from tasks.py in tests) does not create a Flask app.
    if name == 'celery':
        global celery
        celery = make_celery()
        return celery
    raise AttributeError(name)
