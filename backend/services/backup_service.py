# backend/services/backup_service.py
"""PostgreSQL backups with pg_dump.

* pg_dump runs without a shell, with an argument list: nothing from the
  environment or the request is interpreted by a shell.
* The password goes through PGPASSWORD, so it never appears in the process
  list or in logs.
* Output is pg_dump's custom format (restore with pg_restore).
* Retention only deletes files this service created (backup_*.dump).
"""
import os
import shutil
import subprocess
from datetime import datetime, timedelta

from sqlalchemy.engine import make_url

BACKUP_PREFIX = 'backup_'
BACKUP_SUFFIX = '.dump'


class BackupError(Exception):
    """A backup could not be made; the message is safe to show to an administrator."""


def backup_folder():
    return os.environ.get('BACKUP_FOLDER') or os.path.join(os.getcwd(), 'backups')


def _pg_dump_command(database_url, output_file):
    url = make_url(database_url)
    if not url.drivername.startswith('postgresql'):
        raise BackupError('Backups are only supported for PostgreSQL databases')
    if not url.database:
        raise BackupError('DATABASE_URL has no database name')
    command = ['pg_dump', '--format=custom', '--no-owner', f'--file={output_file}']
    if url.host:
        command.append(f'--host={url.host}')
    if url.port:
        command.append(f'--port={url.port}')
    if url.username:
        command.append(f'--username={url.username}')
    command.append(url.database)
    env = {**os.environ}
    if url.password:
        env['PGPASSWORD'] = url.password
    return command, env


def run_database_backup(database_url=None, folder=None, retention_days=None, timeout=900):
    """Create a backup file. Returns {'file', 'size_bytes', 'created_at', 'removed_old'}."""
    database_url = database_url or os.environ.get('DATABASE_URL')
    if not database_url:
        raise BackupError('DATABASE_URL is not configured')
    if shutil.which('pg_dump') is None:
        raise BackupError('pg_dump is not installed on the server')

    folder = folder or backup_folder()
    os.makedirs(folder, exist_ok=True)
    created_at = datetime.utcnow()
    output_file = os.path.join(folder, f"{BACKUP_PREFIX}{created_at.strftime('%Y%m%d_%H%M%S')}{BACKUP_SUFFIX}")
    command, env = _pg_dump_command(database_url, output_file)

    try:
        subprocess.run(command, env=env, check=True, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        _remove_quietly(output_file)
        raise BackupError('pg_dump timed out')
    except subprocess.CalledProcessError as error:
        _remove_quietly(output_file)
        # pg_dump's stderr names the failure (e.g. authentication) without the password
        detail = (error.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        raise BackupError(f"pg_dump failed: {detail[-1] if detail else 'exit code ' + str(error.returncode)}")

    if retention_days is None:
        retention_days = int(os.environ.get('BACKUP_RETENTION_DAYS', 30))
    removed = remove_old_backups(folder, retention_days, keep=output_file)
    return {
        'file': os.path.basename(output_file),
        'size_bytes': os.path.getsize(output_file),
        'created_at': created_at.isoformat(),
        'removed_old': removed,
    }


def remove_old_backups(folder, retention_days, keep=None):
    """Delete backup_*.dump files older than retention_days. Returns how many."""
    cutoff = datetime.now() - timedelta(days=retention_days)
    removed = 0
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if (name.startswith(BACKUP_PREFIX) and name.endswith(BACKUP_SUFFIX) and path != keep
                and os.path.isfile(path) and datetime.fromtimestamp(os.path.getmtime(path)) < cutoff):
            os.remove(path)
            removed += 1
    return removed


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass
