# backend/services/backup_service.py
"""PostgreSQL backups with pg_dump.

* pg_dump runs without a shell, with an argument list: nothing from the
  environment or the request is interpreted by a shell.
* The password goes through PGPASSWORD, so it never appears in the process
  list or in logs.
* Output is pg_dump's custom format (restore with pg_restore).
* Retention only deletes files this service created (backup_*.dump and
  their .json manifests and _uploads.tar.gz archives).

create_backup() is what the scheduled job and the API use (Phase 6):
* pg_dump runs on an exported snapshot, and the row counts and ledger totals
  recorded in the manifest are read in that same snapshot, so a restore can
  be checked against exactly what was dumped.
* The attachments folder is archived next to the dump (the database only
  holds their metadata).
* backup_<stamp>.json (the manifest) holds SHA-256 checksums of both files,
  the Alembic revision, row counts and posted ledger totals. Restores and the
  daily check (services/restore_service.py) verify against it.

Phase 8: with BACKUP_ENCRYPTION_KEY set, the dump and the uploads archive are
encrypted (AES-256-GCM, services/backup_crypto.py) before the manifest is
written, the checksums are those of the encrypted files, and the manifest is
signed (HMAC-SHA256). The plaintext dump only exists until it is encrypted.
BACKUP_REQUIRE_ENCRYPTION=true refuses to make a backup without a key.
"""
import hashlib
from utils.clock import utcnow, utc_from_timestamp
import json
import os
import re
import shutil
import subprocess
import tarfile
from datetime import datetime, timedelta

from sqlalchemy.engine import make_url

BACKUP_PREFIX = 'backup_'
BACKUP_SUFFIX = '.dump'
MANIFEST_SUFFIX = '.json'
UPLOADS_SUFFIX = '_uploads.tar.gz'
MANIFEST_VERSION = 1

# Row counts recorded in the manifest and checked after a restore
VERIFIED_TABLES = ('accounts', 'journal_entries', 'journal_entry_lines', 'users', 'roles', 'grants',
                   'projects', 'supplier_invoices', 'payments', 'fixed_assets', 'attachments', 'audit_logs')


class BackupError(Exception):
    """A backup could not be made; the message is safe to show to an administrator."""


def backup_folder():
    return os.environ.get('BACKUP_FOLDER') or os.path.join(os.getcwd(), 'backups')


def _pg_dump_command(database_url, output_file, snapshot=None):
    url = make_url(database_url)
    if not url.drivername.startswith('postgresql'):
        raise BackupError('Backups are only supported for PostgreSQL databases')
    if not url.database:
        raise BackupError('DATABASE_URL has no database name')
    command = ['pg_dump', '--format=custom', '--no-owner', f'--file={output_file}']
    if snapshot:
        command.append(f'--snapshot={snapshot}')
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


def run_database_backup(database_url=None, folder=None, retention_days=None, timeout=900,
                        snapshot=None, created_at=None):
    """Create a dump file. Returns {'file', 'size_bytes', 'created_at', 'removed_old'}.

    The low-level step; create_backup() adds the snapshot, manifest and uploads."""
    database_url = database_url or os.environ.get('DATABASE_OWNER_URL') or os.environ.get('DATABASE_URL')
    if not database_url:
        raise BackupError('DATABASE_URL is not configured')
    if shutil.which('pg_dump') is None:
        raise BackupError('pg_dump is not installed on the server')

    folder = folder or backup_folder()
    os.makedirs(folder, exist_ok=True)
    created_at = created_at or utcnow()
    output_file = os.path.join(folder, f"{BACKUP_PREFIX}{created_at.strftime('%Y%m%d_%H%M%S')}{BACKUP_SUFFIX}")
    command, env = _pg_dump_command(database_url, output_file, snapshot)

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
    """Delete backups older than retention_days (dump, manifest and uploads
    archive together). Returns how many dumps were removed."""
    cutoff = datetime.now() - timedelta(days=retention_days)
    removed = 0
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if (name.startswith(BACKUP_PREFIX) and name.endswith(BACKUP_SUFFIX) and path != keep
                and os.path.isfile(path) and datetime.fromtimestamp(os.path.getmtime(path)) < cutoff):
            os.remove(path)
            stem = path[:-len(BACKUP_SUFFIX)]
            for companion in (stem + MANIFEST_SUFFIX, stem + UPLOADS_SUFFIX):
                _remove_quietly(companion)
            removed += 1
    return removed


def tool_major_version(tool):
    """Major version of a PostgreSQL client tool ('pg_restore (PostgreSQL) 17.2' -> 17), or None."""
    try:
        output = subprocess.run([tool, '--version'], check=True, capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(rb'(\d+)(?:\.\d+)?', output or b'')
    return int(match.group(1)) if match else None


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def database_facts(connection):
    """Row counts, posted ledger totals and the schema revision, read through
    `connection` (a SQLAlchemy connection; inside the backup snapshot)."""
    from sqlalchemy import inspect, text
    existing = set(inspect(connection).get_table_names())
    counts = {table: connection.execute(text(f'SELECT COUNT(*) FROM {table}')).scalar()
              for table in VERIFIED_TABLES if table in existing}
    totals = connection.execute(text(
        'SELECT COALESCE(SUM(l.base_debit), 0), COALESCE(SUM(l.base_credit), 0) '
        'FROM journal_entry_lines l JOIN journal_entries e ON e.id = l.journal_entry_id '
        'WHERE e.is_posted')).one() if 'journal_entry_lines' in existing else (0, 0)
    revision = connection.execute(text('SELECT version_num FROM alembic_version')).scalar() \
        if 'alembic_version' in existing else None
    return {
        'alembic_revision': revision,
        'row_counts': counts,
        'posted_base_debit': f'{totals[0]:.2f}',
        'posted_base_credit': f'{totals[1]:.2f}',
    }


def _archive_uploads(upload_folder, archive_path):
    """tar.gz of the attachments; returns the number of files archived."""
    source = os.path.join(upload_folder, 'attachments') if upload_folder else None
    count = 0
    with tarfile.open(archive_path, 'w:gz') as archive:
        if source and os.path.isdir(source):
            for root, _dirs, files in os.walk(source):
                for name in sorted(files):
                    full = os.path.join(root, name)
                    archive.add(full, arcname=os.path.relpath(full, upload_folder))
                    count += 1
    return count


def create_backup(database_url=None, folder=None, upload_folder=None, retention_days=None, timeout=1800):
    """Consistent backup: snapshot dump + uploads archive + manifest.

    Returns the manifest (dict). Raises BackupError.
    """
    from sqlalchemy import create_engine
    database_url = database_url or os.environ.get('DATABASE_OWNER_URL') or os.environ.get('DATABASE_URL')
    if not database_url:
        raise BackupError('DATABASE_URL is not configured')
    if not make_url(database_url).drivername.startswith('postgresql'):
        raise BackupError('Backups are only supported for PostgreSQL databases')
    if shutil.which('pg_dump') is None:
        raise BackupError('pg_dump is not installed on this machine')
    from services import backup_crypto
    try:
        master_key = backup_crypto.current_key()
    except backup_crypto.BackupCryptoError as error:
        raise BackupError(str(error))
    if master_key is None and backup_crypto.encryption_required():
        raise BackupError('BACKUP_REQUIRE_ENCRYPTION is set but BACKUP_ENCRYPTION_KEY is not configured')
    folder = folder or backup_folder()
    os.makedirs(folder, exist_ok=True)
    created_at = utcnow()

    engine = create_engine(database_url, isolation_level='REPEATABLE READ', pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            from sqlalchemy import text
            # The snapshot stays valid while this transaction is open: pg_dump
            # and the facts below see exactly the same data.
            snapshot = connection.execute(text('SELECT pg_export_snapshot()')).scalar()
            facts = database_facts(connection)
            server_major = int(connection.execute(text('SHOW server_version_num')).scalar()) // 10000
            result = run_database_backup(database_url, folder=folder, retention_days=retention_days,
                                         timeout=timeout, snapshot=snapshot, created_at=created_at)
            connection.rollback()
    except BackupError:
        raise
    except Exception as error:  # connection problems, missing permissions
        raise BackupError(f'Backup failed: {error.__class__.__name__}: {str(error).splitlines()[0][:200]}')
    finally:
        engine.dispose()

    dump_path = os.path.join(folder, result['file'])
    stem = dump_path[:-len(BACKUP_SUFFIX)]
    uploads_path = stem + UPLOADS_SUFFIX
    upload_files = _archive_uploads(upload_folder, uploads_path)
    encryption = None
    if master_key is not None:
        for path in (dump_path, uploads_path):
            _encrypt_in_place(path, master_key)
        encryption = {'algorithm': backup_crypto.FILE_ALGORITHM, 'key_id': backup_crypto.key_id(master_key)}
    manifest = {
        'manifest_version': MANIFEST_VERSION,
        'created_at': created_at.isoformat() + 'Z',
        'database': {'file': result['file'], 'size_bytes': os.path.getsize(dump_path),
                     'sha256': sha256_file(dump_path), 'format': 'pg_dump custom'},
        'uploads': {'file': os.path.basename(uploads_path), 'size_bytes': os.path.getsize(uploads_path),
                    'sha256': sha256_file(uploads_path), 'file_count': upload_files},
        # pg_restore must be at least as new as pg_dump to read the archive
        'tools': {'pg_dump': tool_major_version('pg_dump'), 'server': server_major},
        **facts,
        'encryption': encryption,
        'removed_old': result['removed_old'],
    }
    if master_key is not None:
        backup_crypto.sign_manifest(manifest, master_key)
    with open(stem + MANIFEST_SUFFIX, 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle, indent=2)
    # The set holds all financial data: owner-only (no effect on Windows)
    for path in (dump_path, uploads_path, stem + MANIFEST_SUFFIX):
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    manifest['manifest'] = os.path.basename(stem + MANIFEST_SUFFIX)
    return manifest


def list_backups(folder=None):
    """Manifests in the folder, newest first (dumps without a manifest are listed too)."""
    folder = folder or backup_folder()
    if not os.path.isdir(folder):
        return []
    entries = []
    for name in sorted(os.listdir(folder), reverse=True):
        if not (name.startswith(BACKUP_PREFIX) and name.endswith(BACKUP_SUFFIX)):
            continue
        stem = os.path.join(folder, name[:-len(BACKUP_SUFFIX)])
        manifest = None
        if os.path.exists(stem + MANIFEST_SUFFIX):
            try:
                with open(stem + MANIFEST_SUFFIX, encoding='utf-8') as handle:
                    manifest = json.load(handle)
            except (OSError, ValueError):
                manifest = None
        entries.append({'file': name, 'manifest': manifest,
                        'modified_at': utc_from_timestamp(os.path.getmtime(os.path.join(folder, name)))
                        .isoformat() + 'Z'})
    return entries


def _encrypt_in_place(path, master_key):
    from services import backup_crypto
    encrypted = path + '.enc-tmp'
    try:
        backup_crypto.encrypt_file(path, encrypted, master_key)
        os.replace(encrypted, path)
    except Exception:
        _remove_quietly(encrypted)
        _remove_quietly(path)  # never leave a plaintext copy behind
        raise


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass
