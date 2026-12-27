# backend/services/restore_drill.py
"""Restore drill: prove that the newest backup can be restored, and measure
the RPO and RTO it gives (Phase 6).

run_drill() empties a *dedicated* drill database, restores the newest backup
into it with restore_service.restore_backup() (which verifies checksums, the
schema revision, row counts and ledger totals), restores the attachments into
a temporary folder, and returns a report:

* rpo_hours   - age of the backup when the drill started: the data that would
                be lost if production failed at that moment;
* rto_seconds - time from "start restore" to "verified database": the
                technical part of the recovery time (people, DNS and the
                application restart come on top; see docs/operations-runbook.md).

The drill database must not be the application database: run_drill() compares
host, port and database name and refuses when they match.
"""
import os
from utils.clock import utcnow
import shutil
import tempfile
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from services.backup_service import backup_folder, create_backup, list_backups
from services.restore_service import RestoreError, restore_backup


def _same_database(first, second):
    a, b = make_url(first), make_url(second)
    return ((a.host or 'localhost'), a.port or 5432, a.database) == ((b.host or 'localhost'), b.port or 5432, b.database)


def reset_drill_database(target_url):
    """Drop and recreate the public schema of the drill database."""
    engine = create_engine(target_url, isolation_level='AUTOCOMMIT')
    try:
        with engine.connect() as connection:
            connection.execute(text('DROP SCHEMA IF EXISTS public CASCADE'))
            connection.execute(text('CREATE SCHEMA public'))
    finally:
        engine.dispose()


def run_drill(target_url, source_url=None, folder=None, upload_folder=None, make_new_backup=True):
    """Back up (optionally), restore into the drill database, verify. Returns the report."""
    source_url = source_url or os.environ.get('DATABASE_OWNER_URL') or os.environ.get('DATABASE_URL')
    if not target_url:
        raise RestoreError('No drill database URL given')
    if source_url and _same_database(source_url, target_url):
        raise RestoreError('The drill database is the application database; use a separate database')
    folder = folder or backup_folder()
    started_at = utcnow()

    backup_seconds = None
    if make_new_backup:
        t0 = utcnow()
        create_backup(source_url, folder=folder, upload_folder=upload_folder)
        backup_seconds = round((utcnow() - t0).total_seconds(), 2)

    latest = next((b for b in list_backups(folder) if b['manifest']), None)
    if latest is None:
        raise RestoreError('No backup with a manifest to restore')
    created = datetime.fromisoformat(latest['manifest']['created_at'].rstrip('Z'))
    rpo_hours = round(max(0.0, (started_at - created).total_seconds()) / 3600, 2)

    reset_drill_database(target_url)
    uploads_target = tempfile.mkdtemp(prefix='restore_drill_uploads_')
    try:
        manifest_path = os.path.join(folder, latest['file'])
        try:
            report = restore_backup(manifest_path, target_url, uploads_target=uploads_target)
        except RestoreError as error:
            return {'ok': False, 'backup': latest['file'], 'started_at': started_at.isoformat() + 'Z',
                    'rpo_hours': rpo_hours, 'rto_seconds': None, 'problems': [str(error)]}
    finally:
        shutil.rmtree(uploads_target, ignore_errors=True)
    report.update({'started_at': started_at.isoformat() + 'Z', 'rpo_hours': rpo_hours,
                   'backup_seconds': backup_seconds})
    return report


def report_markdown(report):
    """The drill report as a short markdown section (for docs/restore-drills.md)."""
    lines = [f"### Restore drill {report.get('started_at', '')[:16].replace('T', ' ')} UTC",
             '',
             f"- Result: **{'passed' if report.get('ok') else 'FAILED'}**",
             f"- Backup: `{report.get('backup')}` (taken {report.get('backup_created_at', '?')})",
             f"- RPO at drill time: {report.get('rpo_hours')} h",
             f"- RTO (verify + restore + check + uploads): {report.get('rto_seconds')} s"]
    if report.get('steps'):
        lines.append('- Steps: ' + ', '.join(f'{k.replace("_seconds", "")} {v} s' for k, v in report['steps'].items()))
    if report.get('backup_seconds') is not None:
        lines.append(f"- Backup duration: {report['backup_seconds']} s")
    if report.get('row_counts'):
        lines.append('- Rows verified: ' + ', '.join(f'{k} {v}' for k, v in sorted(report['row_counts'].items())))
    if report.get('posted_base_debit') is not None:
        lines.append(f"- Posted ledger: debit {report['posted_base_debit']} = credit {report['posted_base_credit']}")
    for problem in report.get('problems') or []:
        lines.append(f'- Problem: {problem}')
    return '\n'.join(lines) + '\n'
