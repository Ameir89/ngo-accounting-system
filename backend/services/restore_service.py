# backend/services/restore_service.py
"""Restore a backup made by backup_service.create_backup() and prove it worked.

restore_backup() steps, each timed (the total is the measured RTO):
1. verify  - the manifest signature is valid (Phase 8, see authenticate_manifest)
             and the SHA-256 of the dump and the uploads archive match it;
             encrypted files are decrypted into a private temporary folder,
             which is removed afterwards;
2. restore - pg_restore into the *target* database, which must be empty
             (it never overwrites a database that has tables);
3. check   - the restored database has the manifest's Alembic revision, the same
             row counts and the same posted ledger totals, and its posted
             debits equal its credits;
4. uploads - (optional) the attachments archive is extracted into a folder
             that must be empty, and the file count is checked.

Like backup_service, pg_restore runs without a shell with PGPASSWORD in its
environment, so passwords never reach the command line or the logs.
"""
import json
from utils.clock import utcnow
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
from datetime import datetime

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from services.backup_service import (BACKUP_SUFFIX, MANIFEST_SUFFIX, BackupError, database_facts,  # noqa: F401
                                     list_backups, sha256_file, backup_folder, tool_major_version)


class RestoreError(Exception):
    """The restore or its verification failed; the message is safe to show to an administrator."""


def load_manifest(path):
    if path.endswith(BACKUP_SUFFIX):
        path = path[:-len(BACKUP_SUFFIX)] + MANIFEST_SUFFIX
    try:
        with open(path, encoding='utf-8') as handle:
            manifest = json.load(handle)
    except FileNotFoundError:
        raise RestoreError(f'Manifest not found: {os.path.basename(path)}')
    except ValueError:
        raise RestoreError(f'Manifest is not valid JSON: {os.path.basename(path)}')
    manifest['_folder'] = os.path.dirname(os.path.abspath(path))
    return manifest


def verify_files(manifest):
    """Raise RestoreError unless both files exist and match their checksums."""
    folder = manifest['_folder']
    for part in ('database', 'uploads'):
        info = manifest.get(part) or {}
        path = os.path.join(folder, info.get('file', ''))
        if not info.get('file') or not os.path.isfile(path):
            raise RestoreError(f'{part} file missing: {info.get("file")}')
        if sha256_file(path) != info.get('sha256'):
            raise RestoreError(f'{part} file is corrupt: checksum mismatch for {info["file"]}')
    return True


def authenticate_manifest(manifest, allow_unsigned=False):
    """Check the manifest signature; return the backup key, or None for a plain backup.

    * A signed manifest needs a configured key with its key_id and a valid
      signature, otherwise the restore stops.
    * An unsigned manifest is refused while a backup key is configured (an
      attacker could put a forged, unsigned set in place of a real one), unless
      allow_unsigned is given for a backup made before encryption was turned on.
    """
    from services import backup_crypto
    try:
        keys = backup_crypto.all_keys()
        if manifest.get('signature'):
            master = backup_crypto.verify_manifest(manifest, keys)
        elif manifest.get('encryption'):
            raise backup_crypto.BackupCryptoError('the backup is encrypted but its manifest is not signed')
        elif keys and not allow_unsigned:
            raise backup_crypto.BackupCryptoError(
                'the manifest is not signed although a backup key is configured; '
                'use --allow-unsigned only for a backup made before encryption was enabled')
        else:
            return None
        encryption = manifest.get('encryption')
        if encryption:
            if encryption.get('algorithm') != backup_crypto.FILE_ALGORITHM:
                raise backup_crypto.BackupCryptoError(f"unknown encryption {encryption.get('algorithm')}")
            master = backup_crypto.find_key(encryption.get('key_id'), keys)
            if master is None:
                raise backup_crypto.BackupCryptoError(
                    f"no configured backup key matches key_id {encryption.get('key_id')}")
        return master
    except backup_crypto.BackupCryptoError as error:
        raise RestoreError(f'Backup authentication failed: {error}')


def _plain_file(manifest, part, master, workdir):
    """Path of the usable (decrypted) file of `part`; decrypts into workdir when needed."""
    from services import backup_crypto
    path = os.path.join(manifest['_folder'], manifest[part]['file'])
    if not manifest.get('encryption'):
        return path
    plain = os.path.join(workdir, manifest[part]['file'])
    try:
        backup_crypto.decrypt_file(path, plain, master)
    except backup_crypto.BackupCryptoError as error:
        raise RestoreError(f'Backup authentication failed: {error}')
    return plain


def _connection_args(url):
    args = [f'--dbname={url.database}']
    if url.host:
        args.append(f'--host={url.host}')
    if url.port:
        args.append(f'--port={url.port}')
    if url.username:
        args.append(f'--username={url.username}')
    return args


def _pg_restore_command(target_url, dump_path):
    url = make_url(target_url)
    if not url.drivername.startswith('postgresql'):
        raise RestoreError('Restores are only supported into PostgreSQL databases')
    if not url.database:
        raise RestoreError('The target URL has no database name')
    command = ['pg_restore', '--no-owner', '--no-privileges', '--exit-on-error', '--single-transaction',
               *_connection_args(url), dump_path]
    env = {**os.environ}
    if url.password:
        env['PGPASSWORD'] = url.password
    return command, env


# Settings that pg_restore 17+ writes but older servers do not know
_NEWER_CLIENT_SETTINGS = (b'SET transaction_timeout',)


def _restore_through_psql(target_url, dump_path, timeout):
    """pg_restore -f - | (drop settings unknown to the server) | psql, in one transaction.

    Used when pg_restore is newer than the server (for example client 17 from
    the Debian image against a PostgreSQL 15 server): pg_restore would send
    SET transaction_timeout, which the older server rejects.
    """
    url = make_url(target_url)
    _command, env = _pg_restore_command(target_url, dump_path)
    if shutil.which('psql') is None:
        raise RestoreError('psql is not installed on this machine')
    restore = ['pg_restore', '--no-owner', '--no-privileges', '--file=-', dump_path]
    psql = ['psql', '--no-psqlrc', '--quiet', '--single-transaction', '--set=ON_ERROR_STOP=1',
            *_connection_args(url)]
    deadline = time.monotonic() + timeout
    # stderr goes to temporary files so neither process can block on a full pipe
    with tempfile.TemporaryFile() as restore_err, tempfile.TemporaryFile() as psql_err:
        producer = subprocess.Popen(restore, env=env, stdout=subprocess.PIPE, stderr=restore_err)
        consumer = subprocess.Popen(psql, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=psql_err)
        timed_out = False
        try:
            for line in producer.stdout:
                if line.startswith(_NEWER_CLIENT_SETTINGS):
                    continue
                consumer.stdin.write(line)
                if time.monotonic() > deadline:
                    timed_out = True
                    break
            consumer.stdin.close()
            if not timed_out:
                producer.wait(timeout=max(1, deadline - time.monotonic()))
                consumer.wait(timeout=max(1, deadline - time.monotonic()))
        except BrokenPipeError:
            pass  # psql stopped on an error; its exit code and message are reported below
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            for process in (producer, consumer):
                if process.poll() is None:
                    process.kill()
                process.wait()
            for stream in (producer.stdout, consumer.stdin):
                try:
                    stream.close()
                except OSError:
                    pass  # the pipe is already broken; nothing left to flush
        if timed_out:
            raise RestoreError('pg_restore timed out')
        for name, process, err in (('psql', consumer, psql_err), ('pg_restore', producer, restore_err)):
            if process.returncode:
                err.seek(0)
                detail = err.read().decode('utf-8', 'replace').strip().splitlines()
                raise RestoreError(f"{name} failed: {detail[-1] if detail else 'exit code ' + str(process.returncode)}")


def _run_pg_restore(target_url, dump_path, timeout):
    command, env = _pg_restore_command(target_url, dump_path)
    try:
        subprocess.run(command, env=env, check=True, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise RestoreError('pg_restore timed out')
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        raise RestoreError(f"pg_restore failed: {detail[-1] if detail else 'exit code ' + str(error.returncode)}")


def compare_facts(expected, actual):
    """List of human-readable differences between manifest facts and the restored database."""
    problems = []
    if expected.get('alembic_revision') != actual.get('alembic_revision'):
        problems.append(f"schema revision {actual.get('alembic_revision')} != {expected.get('alembic_revision')}")
    for table, count in (expected.get('row_counts') or {}).items():
        restored = (actual.get('row_counts') or {}).get(table)
        if restored != count:
            problems.append(f'{table}: {restored} rows restored, {count} in the backup')
    for key in ('posted_base_debit', 'posted_base_credit'):
        if expected.get(key) != actual.get(key):
            problems.append(f'{key}: {actual.get(key)} restored, {expected.get(key)} in the backup')
    if actual.get('posted_base_debit') != actual.get('posted_base_credit'):
        problems.append('restored ledger is not balanced (posted debits != credits)')
    return problems


def restore_backup(manifest_path, target_url, uploads_target=None, timeout=3600, allow_unsigned=False):
    """Restore into an empty database and verify it. Returns a report dict; raises RestoreError."""
    manifest = load_manifest(manifest_path)
    started = time.perf_counter()
    t0 = time.perf_counter()
    master = authenticate_manifest(manifest, allow_unsigned=allow_unsigned)
    verify_files(manifest)
    workdir = tempfile.mkdtemp(prefix='ngo-restore-', dir=os.environ.get('RESTORE_WORK_FOLDER') or None) if manifest.get('encryption') else None
    try:
        return _restore_verified(manifest, master, workdir, target_url, uploads_target, timeout, started, t0)
    finally:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)


def _restore_verified(manifest, master, workdir, target_url, uploads_target, timeout, started, t0):
    steps = {}
    dump_path = _plain_file(manifest, 'database', master, workdir)
    steps['verify_seconds'] = round(time.perf_counter() - t0, 2)

    if shutil.which('pg_restore') is None:
        raise RestoreError('pg_restore is not installed on this machine')
    client_major = tool_major_version('pg_restore')
    dumped_with = (manifest.get('tools') or {}).get('pg_dump')
    if client_major and dumped_with and client_major < dumped_with:
        # pg_restore cannot read archives written by a newer pg_dump
        raise RestoreError(f'This backup was made with pg_dump {dumped_with}; pg_restore {client_major} '
                           f'cannot read it. Install PostgreSQL client tools {dumped_with} or newer.')
    engine = create_engine(target_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            tables = inspect(connection).get_table_names()
        if tables:
            raise RestoreError('The target database is not empty; restore only into a new, empty database '
                               f'({len(tables)} table(s) found)')

        with engine.connect() as connection:
            server_major = int(connection.execute(text('SHOW server_version_num')).scalar()) // 10000
        method = 'pg_restore'
        t0 = time.perf_counter()
        if client_major and client_major >= 17 and server_major < 17:
            method = 'pg_restore | psql'
            _restore_through_psql(target_url, dump_path, timeout)
        else:
            _run_pg_restore(target_url, dump_path, timeout)
        steps['restore_seconds'] = round(time.perf_counter() - t0, 2)

        t0 = time.perf_counter()
        with engine.connect() as connection:
            actual = database_facts(connection)
        steps['check_seconds'] = round(time.perf_counter() - t0, 2)
    finally:
        engine.dispose()

    problems = compare_facts(manifest, actual)

    uploads_restored = None
    if uploads_target:
        t0 = time.perf_counter()
        uploads_restored = extract_uploads(manifest, uploads_target, master=master, workdir=workdir)
        steps['uploads_seconds'] = round(time.perf_counter() - t0, 2)
        expected_files = manifest['uploads'].get('file_count', 0)
        if uploads_restored != expected_files:
            problems.append(f'uploads: {uploads_restored} files restored, {expected_files} in the backup')

    report = {
        'backup': manifest['database']['file'],
        'backup_created_at': manifest['created_at'],
        'restored_at': utcnow().isoformat() + 'Z',
        'target': make_url(target_url).render_as_string(hide_password=True),
        'steps': steps,
        'method': method,
        'server_version': server_major,
        'client_version': client_major,
        'rto_seconds': round(time.perf_counter() - started, 2),
        'row_counts': actual['row_counts'],
        'alembic_revision': actual['alembic_revision'],
        'posted_base_debit': actual['posted_base_debit'],
        'posted_base_credit': actual['posted_base_credit'],
        'uploads_restored': uploads_restored,
        'encrypted': bool(manifest.get('encryption')),
        'signed': bool(manifest.get('signature')),
        'problems': problems,
        'ok': not problems,
    }
    if problems:
        raise RestoreError('Restore verification failed: ' + '; '.join(problems))
    return report


def extract_uploads(manifest, target_folder, master=None, workdir=None):
    """Extract the attachments archive into an empty folder; returns the file count."""
    os.makedirs(target_folder, exist_ok=True)
    if os.listdir(target_folder):
        raise RestoreError('The uploads target folder is not empty')
    if manifest.get('encryption'):
        own_workdir = workdir is None
        workdir = workdir or tempfile.mkdtemp(prefix='ngo-restore-', dir=os.environ.get('RESTORE_WORK_FOLDER') or None)
        try:
            return _extract_archive(_plain_file(manifest, 'uploads', master, workdir), target_folder)
        finally:
            if own_workdir:
                shutil.rmtree(workdir, ignore_errors=True)
    return _extract_archive(os.path.join(manifest['_folder'], manifest['uploads']['file']), target_folder)


def _extract_archive(archive_path, target_folder):
    count = 0
    target_root = os.path.realpath(target_folder)
    with tarfile.open(archive_path, 'r:gz') as archive:
        for member in archive.getmembers():
            destination = os.path.realpath(os.path.join(target_root, member.name))
            # Refuse links, devices and paths that would escape the target folder
            if not member.isfile() and not member.isdir():
                raise RestoreError(f'Unexpected entry in the uploads archive: {member.name}')
            if os.path.commonpath([target_root, destination]) != target_root:
                raise RestoreError(f'Unsafe path in the uploads archive: {member.name}')
            if hasattr(tarfile, 'data_filter'):  # Python 3.12+ (and security releases of older ones)
                archive.extract(member, target_root, filter='data')
            else:
                archive.extract(member, target_root)
            count += member.isfile()
    return count


def backup_health(folder=None, max_age_hours=26, now=None):
    """State of the newest backup for monitoring: age against the RPO, checksums.

    Returns {'ok', 'latest', 'age_hours', 'max_age_hours', 'problems'}.
    """
    now = now or utcnow()
    problems = []
    backups = list_backups(folder or backup_folder())
    latest = next((b for b in backups if b['manifest']), None)
    age_hours = None
    if latest is None:
        problems.append('no backup with a manifest found')
    else:
        created = datetime.fromisoformat(latest['manifest']['created_at'].rstrip('Z'))
        age_hours = round((now - created).total_seconds() / 3600, 1)
        if age_hours > max_age_hours:
            problems.append(f'latest backup is {age_hours} h old (limit {max_age_hours} h)')
        manifest = dict(latest['manifest'], _folder=folder or backup_folder())
        try:
            authenticate_manifest(manifest)
            verify_files(manifest)
        except RestoreError as error:
            problems.append(str(error))
        from services import backup_crypto
        if not manifest.get('encryption') and backup_crypto.encryption_required():
            problems.append('latest backup is not encrypted (BACKUP_REQUIRE_ENCRYPTION is set)')
    return {'ok': not problems, 'latest': latest['file'] if latest else None, 'age_hours': age_hours,
            'max_age_hours': max_age_hours, 'backups': len(backups), 'problems': problems}
