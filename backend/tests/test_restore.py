# backend/tests/test_restore.py
"""Backup manifests, restore verification, backup health and the restore drill (Phase 6).

The unit tests need no PostgreSQL. The end-to-end tests at the bottom make a
real pg_dump backup and restore it; they run when RESTORE_TEST_DATABASE_URL
points at a PostgreSQL server where the user may create databases (CI sets
it), and are skipped otherwise.
"""
import io
from utils.clock import utcnow
import json
import os
import shutil
import tarfile
import uuid
from datetime import datetime, timedelta

import pytest

from services import backup_service, restore_drill, restore_service
from services.backup_service import (BackupError, create_backup, list_backups, remove_old_backups,
                                     sha256_file)
from services.restore_service import (RestoreError, backup_health, compare_facts, extract_uploads,
                                      load_manifest, verify_files)

FACTS = {
    'alembic_revision': '0008',
    'row_counts': {'accounts': 46, 'journal_entry_lines': 10},
    'posted_base_debit': '100.00',
    'posted_base_credit': '100.00',
}


def _write_backup(folder, stamp='20261201_013000', created_at=None, uploads=None):
    """A backup set on disk as create_backup() writes it (fake dump bytes)."""
    folder = str(folder)
    os.makedirs(folder, exist_ok=True)
    stem = os.path.join(folder, f'backup_{stamp}')
    with open(stem + '.dump', 'wb') as handle:
        handle.write(b'PGDMP fake dump ' + stamp.encode())
    with tarfile.open(stem + '_uploads.tar.gz', 'w:gz') as archive:
        for name, data in (uploads or {'attachments/2026/a.pdf': b'%PDF-1'}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    manifest = {
        'manifest_version': 1,
        'created_at': (created_at or utcnow()).isoformat() + 'Z',
        'database': {'file': f'backup_{stamp}.dump', 'size_bytes': os.path.getsize(stem + '.dump'),
                     'sha256': sha256_file(stem + '.dump')},
        'uploads': {'file': f'backup_{stamp}_uploads.tar.gz', 'size_bytes': 0,
                    'sha256': sha256_file(stem + '_uploads.tar.gz'), 'file_count': len(uploads or [1])},
        **FACTS,
    }
    with open(stem + '.json', 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle)
    return stem + '.json'


# --- manifest and checksums -------------------------------------------------

def test_manifest_is_found_from_the_dump_name_and_files_verify(tmp_path):
    path = _write_backup(tmp_path)
    manifest = load_manifest(path.replace('.json', '.dump'))
    assert manifest['alembic_revision'] == '0008'
    assert verify_files(manifest) is True


def test_corrupt_or_missing_files_are_detected(tmp_path):
    path = _write_backup(tmp_path)
    manifest = load_manifest(path)
    with open(path.replace('.json', '.dump'), 'ab') as handle:
        handle.write(b'x')
    with pytest.raises(RestoreError, match='checksum mismatch'):
        verify_files(manifest)
    os.remove(path.replace('.json', '_uploads.tar.gz'))
    manifest = load_manifest(path)
    manifest['database']['sha256'] = sha256_file(path.replace('.json', '.dump'))
    with pytest.raises(RestoreError, match='uploads file missing'):
        verify_files(manifest)


def test_missing_or_invalid_manifest_is_a_clear_error(tmp_path):
    with pytest.raises(RestoreError, match='not found'):
        load_manifest(str(tmp_path / 'backup_x.json'))
    (tmp_path / 'backup_y.json').write_text('{not json')
    with pytest.raises(RestoreError, match='not valid JSON'):
        load_manifest(str(tmp_path / 'backup_y.json'))


def test_compare_facts_reports_every_difference():
    assert compare_facts(FACTS, FACTS) == []
    restored = {**FACTS, 'alembic_revision': '0007', 'row_counts': {'accounts': 45, 'journal_entry_lines': 10},
                'posted_base_credit': '99.00'}
    problems = compare_facts(FACTS, restored)
    assert any('schema revision' in p for p in problems)
    assert any(p.startswith('accounts: 45') for p in problems)
    assert any('posted_base_credit' in p for p in problems)
    assert any('not balanced' in p for p in problems)


def test_retention_removes_manifest_and_uploads_with_the_dump(tmp_path):
    old = _write_backup(tmp_path, stamp='20200101_000000')
    new = _write_backup(tmp_path, stamp='20261201_000000')
    past = (datetime.now() - timedelta(days=90)).timestamp()
    for suffix in ('.dump', '.json', '_uploads.tar.gz'):
        os.utime(old.replace('.json', suffix), (past, past))
    (tmp_path / 'notes.json').write_text('{}')
    os.utime(tmp_path / 'notes.json', (past, past))
    remove_old_backups(str(tmp_path), 30)
    names = set(os.listdir(tmp_path))
    assert not any(name.startswith('backup_20200101') for name in names)
    assert {os.path.basename(new), 'notes.json'} <= names
    assert [entry['file'] for entry in list_backups(str(tmp_path))] == ['backup_20261201_000000.dump']


def test_create_backup_refuses_non_postgres(tmp_path):
    with pytest.raises(BackupError, match='only supported for PostgreSQL'):
        create_backup('sqlite:///x.db', folder=str(tmp_path))


# --- uploads archive ----------------------------------------------------------

def _evil_archive(folder, member):
    path = _write_backup(folder)
    archive_path = path.replace('.json', '_uploads.tar.gz')
    with tarfile.open(archive_path, 'w:gz') as archive:
        archive.addfile(member, io.BytesIO(b'x' * member.size))
    return load_manifest(path)


def test_uploads_are_extracted_into_an_empty_folder_only(tmp_path):
    manifest = load_manifest(_write_backup(tmp_path / 'b', uploads={'attachments/1/a.pdf': b'1',
                                                                      'attachments/2/b.pdf': b'2'}))
    target = tmp_path / 'restored'
    assert extract_uploads(manifest, str(target)) == 2
    assert (target / 'attachments' / '2' / 'b.pdf').read_bytes() == b'2'
    with pytest.raises(RestoreError, match='not empty'):
        extract_uploads(manifest, str(target))


def test_uploads_archive_with_path_traversal_is_refused(tmp_path):
    member = tarfile.TarInfo('../../outside.txt')
    member.size = 1
    manifest = _evil_archive(tmp_path / 'b', member)
    with pytest.raises(RestoreError, match='Unsafe path'):
        extract_uploads(manifest, str(tmp_path / 'restored'))
    assert not (tmp_path / 'outside.txt').exists()


def test_uploads_archive_with_a_link_is_refused(tmp_path):
    member = tarfile.TarInfo('attachments/link')
    member.type = tarfile.SYMTYPE
    member.linkname = '/etc/passwd'
    manifest = _evil_archive(tmp_path / 'b', member)
    with pytest.raises(RestoreError, match='Unexpected entry'):
        extract_uploads(manifest, str(tmp_path / 'restored'))


def test_archive_contains_only_the_attachments_folder(tmp_path):
    uploads = tmp_path / 'uploads'
    (uploads / 'attachments' / '7').mkdir(parents=True)
    (uploads / 'attachments' / '7' / 'r.pdf').write_bytes(b'%PDF')
    (uploads / 'tmp-import.csv').write_text('not an attachment')
    archive = tmp_path / 'u.tar.gz'
    assert backup_service._archive_uploads(str(uploads), str(archive)) == 1
    with tarfile.open(archive) as handle:
        assert handle.getnames() == ['attachments/7/r.pdf']
    assert backup_service._archive_uploads(None, str(tmp_path / 'empty.tar.gz')) == 0


# --- health (RPO) ------------------------------------------------------------

def test_backup_health_checks_age_and_checksums(tmp_path):
    now = datetime(2026, 12, 2, 0, 0)
    _write_backup(tmp_path, stamp='20261201_013000', created_at=datetime(2026, 12, 1, 1, 30))
    health = backup_health(str(tmp_path), max_age_hours=26, now=now)
    assert health['ok'] and health['age_hours'] == 22.5
    assert health['latest'] == 'backup_20261201_013000.dump'

    late = backup_health(str(tmp_path), max_age_hours=26, now=now + timedelta(hours=24))
    assert not late['ok'] and 'old (limit 26 h)' in late['problems'][0]

    with open(tmp_path / 'backup_20261201_013000.dump', 'ab') as handle:
        handle.write(b'x')
    assert 'checksum mismatch' in backup_health(str(tmp_path), now=now)['problems'][0]


def test_backup_health_without_backups(tmp_path):
    health = backup_health(str(tmp_path / 'none'))
    assert not health['ok'] and health['problems'] == ['no backup with a manifest found']


# --- drill guard rails, scheduling, API, tasks --------------------------------

def test_drill_refuses_the_application_database():
    with pytest.raises(RestoreError, match='is the application database'):
        restore_drill.run_drill('postgresql://u:x@db:5432/ngo', 'postgresql://other:y@db/ngo')


def test_restore_refuses_tools_older_than_the_dump(tmp_path, monkeypatch):
    path = _write_backup(tmp_path)
    with open(path, encoding='utf-8') as handle:
        manifest = json.load(handle)
    manifest['tools'] = {'pg_dump': 18, 'server': 15}
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle)
    monkeypatch.setattr(restore_service.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(restore_service, 'tool_major_version', lambda tool: 16)
    with pytest.raises(RestoreError, match='made with pg_dump 18; pg_restore 16'):
        restore_service.restore_backup(path, 'postgresql://u:p@nowhere.invalid/x')


def test_restore_refuses_non_postgres_target(tmp_path):
    with pytest.raises(RestoreError, match='only supported into PostgreSQL'):
        restore_service._pg_restore_command('sqlite:///x.db', 'x.dump')


def test_drill_report_markdown():
    text = restore_drill.report_markdown({'ok': True, 'started_at': '2026-12-25T10:00:00Z', 'backup': 'b.dump',
                                          'rpo_hours': 1.5, 'rto_seconds': 3.2,
                                          'steps': {'restore_seconds': 3.0},
                                          'posted_base_debit': '1.00', 'posted_base_credit': '1.00'})
    assert '**passed**' in text and 'RPO at drill time: 1.5 h' in text and 'restore 3.0 s' in text


def test_backup_interval_sets_the_schedule(monkeypatch):
    import celery_app
    monkeypatch.setenv('BACKUP_INTERVAL_HOURS', '6')
    assert celery_app._backup_schedule().hour == {0, 6, 12, 18}
    monkeypatch.setenv('BACKUP_INTERVAL_HOURS', '24')
    assert celery_app._backup_schedule().hour == {1}
    monkeypatch.setenv('BACKUP_INTERVAL_HOURS', '5')
    with pytest.raises(ValueError):
        celery_app._backup_schedule()
    assert {'verify-backups', 'weekly-restore-drill'} <= set(celery_app.BEAT_SCHEDULE)


def test_backups_endpoint_lists_backups_and_health(client, login, monkeypatch, tmp_path):
    _write_backup(tmp_path)
    monkeypatch.setenv('BACKUP_FOLDER', str(tmp_path))
    response = client.get('/api/v1/data-exchange/backups', headers=login('admin'))
    assert response.status_code == 200
    body = response.get_json()
    assert body['backups'][0]['alembic_revision'] == '0008' and body['health']['ok'] is True
    assert client.get('/api/v1/data-exchange/backups', headers=login('manager')).status_code == 403


def test_verify_task_alerts_when_backups_are_stale(app, monkeypatch, tmp_path):
    import tasks
    monkeypatch.setenv('BACKUP_FOLDER', str(tmp_path))
    alerts = []
    monkeypatch.setattr(tasks, '_send_mail', lambda subject, body: alerts.append((subject, body)) or True)
    assert tasks.run_verify_backups()['ok'] is False
    assert alerts and alerts[0][0] == 'Backup check failed'

    alerts.clear()
    _write_backup(tmp_path)
    assert tasks.run_verify_backups()['ok'] is True and alerts == []


def test_drill_task_is_skipped_without_a_drill_database(app):
    import tasks
    app.config['RESTORE_DRILL_DATABASE_URL'] = None
    assert 'skipped' in tasks.run_restore_drill()


# --- end to end on PostgreSQL ------------------------------------------------

RESTORE_URL = os.environ.get('RESTORE_TEST_DATABASE_URL')
postgres_only = pytest.mark.skipif(not RESTORE_URL, reason='set RESTORE_TEST_DATABASE_URL to run real restores')


@pytest.fixture
def pg_databases():
    """A source database with a small ledger and an empty target; both dropped afterwards."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    assert shutil.which('pg_dump') and shutil.which('pg_restore') and shutil.which('psql'), \
        'RESTORE_TEST_DATABASE_URL is set but the PostgreSQL client tools are not on PATH'
    base = make_url(RESTORE_URL)
    suffix = uuid.uuid4().hex[:8]
    names = {'source': f'restore_src_{suffix}', 'target': f'restore_dst_{suffix}'}
    admin = create_engine(base, isolation_level='AUTOCOMMIT')
    with admin.connect() as connection:
        for name in names.values():
            connection.execute(text(f'CREATE DATABASE {name}'))
    urls = {key: base.set(database=name).render_as_string(hide_password=False) for key, name in names.items()}
    source = create_engine(urls['source'])
    with source.begin() as connection:
        connection.execute(text('CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)'))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0008')"))
        connection.execute(text('CREATE TABLE accounts (id serial PRIMARY KEY, name text)'))
        connection.execute(text('CREATE TABLE journal_entries (id serial PRIMARY KEY, is_posted boolean)'))
        connection.execute(text('CREATE TABLE journal_entry_lines (id serial PRIMARY KEY, '
                                'journal_entry_id int REFERENCES journal_entries(id), '
                                'base_debit numeric(15,2), base_credit numeric(15,2))'))
        connection.execute(text("INSERT INTO accounts (name) SELECT 'A' || g FROM generate_series(1, 20) g"))
        connection.execute(text('INSERT INTO journal_entries (is_posted) SELECT g % 4 <> 0 FROM generate_series(1, 400) g'))
        connection.execute(text('INSERT INTO journal_entry_lines (journal_entry_id, base_debit, base_credit) '
                                'SELECT id, 12.34, 0 FROM journal_entries UNION ALL '
                                'SELECT id, 0, 12.34 FROM journal_entries'))
    source.dispose()
    yield urls
    with admin.connect() as connection:
        for name in names.values():
            connection.execute(text(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)'))
    admin.dispose()


@postgres_only
@pytest.mark.parametrize('method', ['pg_restore', 'pg_restore | psql'])
def test_real_backup_restores_and_verifies(pg_databases, tmp_path, monkeypatch, method):
    if method == 'pg_restore':
        from sqlalchemy import create_engine, text
        engine = create_engine(pg_databases['source'])
        with engine.connect() as connection:
            server = int(connection.execute(text('SHOW server_version_num')).scalar()) // 10000
        engine.dispose()
        client = restore_service.tool_major_version('pg_restore')
        if client >= 17 > server:
            pytest.skip(f'pg_restore {client} cannot restore directly into server {server}')
        monkeypatch.setattr(restore_service, 'tool_major_version', lambda tool: None)
    else:
        monkeypatch.setattr(restore_service, 'tool_major_version', lambda tool: 99)

    uploads = tmp_path / 'uploads' / 'attachments' / '1'
    uploads.mkdir(parents=True)
    (uploads / 'receipt.pdf').write_bytes(b'%PDF-1.7 receipt')
    manifest = create_backup(pg_databases['source'], folder=str(tmp_path / 'backups'),
                             upload_folder=str(tmp_path / 'uploads'))
    assert manifest['tools']['pg_dump'] >= 12 and manifest['tools']['server'] >= 12
    assert manifest['row_counts'] == {'accounts': 20, 'journal_entries': 400, 'journal_entry_lines': 800}
    assert manifest['posted_base_debit'] == manifest['posted_base_credit'] == '3702.00'  # 300 posted x 12.34

    report = restore_service.restore_backup(str(tmp_path / 'backups' / manifest['manifest']),
                                            pg_databases['target'], uploads_target=str(tmp_path / 'restored'))
    assert report['ok'] and report['method'] == method
    assert report['row_counts'] == manifest['row_counts'] and report['alembic_revision'] == '0008'
    assert report['uploads_restored'] == 1
    assert (tmp_path / 'restored' / 'attachments' / '1' / 'receipt.pdf').read_bytes() == b'%PDF-1.7 receipt'
    from sqlalchemy.engine import make_url
    password = make_url(pg_databases['target']).password
    assert not password or password not in report['target']  # never echoed back

    # Restoring again into the now non-empty target is refused
    with pytest.raises(RestoreError, match='not empty'):
        restore_service.restore_backup(str(tmp_path / 'backups' / manifest['manifest']), pg_databases['target'])


@postgres_only
def test_drill_measures_rpo_and_rto(pg_databases, tmp_path):
    report = restore_drill.run_drill(pg_databases['target'], pg_databases['source'],
                                     folder=str(tmp_path / 'backups'), upload_folder=None)
    assert report['ok'], report['problems']
    assert report['rpo_hours'] == 0.0 and report['rto_seconds'] > 0
    # A second drill empties the drill database first
    assert restore_drill.run_drill(pg_databases['target'], pg_databases['source'],
                                   folder=str(tmp_path / 'backups'))['ok']


@postgres_only
def test_real_encrypted_backup_restores_and_tampering_is_refused(pg_databases, tmp_path, monkeypatch):
    """Phase 8: the files on disk are ciphertext, the manifest is signed, and restore decrypts."""
    from services import backup_crypto
    old_key, new_key = backup_crypto.generate_key(), backup_crypto.generate_key()
    monkeypatch.setenv('BACKUP_ENCRYPTION_KEY', old_key)
    monkeypatch.setattr(restore_service, 'tool_major_version', lambda tool: 99)  # works with any server
    uploads = tmp_path / 'uploads' / 'attachments' / '1'
    uploads.mkdir(parents=True)
    (uploads / 'receipt.pdf').write_bytes(b'%PDF-1.7 secret receipt')
    folder = tmp_path / 'backups'
    manifest = create_backup(pg_databases['source'], folder=str(folder), upload_folder=str(tmp_path / 'uploads'))
    assert manifest['encryption']['key_id'] == backup_crypto.key_id(backup_crypto.current_key())
    assert manifest['signature']['algorithm'] == 'HMAC-SHA256'
    dump = (folder / manifest['database']['file']).read_bytes()
    assert dump.startswith(backup_crypto.MAGIC) and b'PGDMP' not in dump
    assert b'secret receipt' not in (folder / manifest['uploads']['file']).read_bytes()
    assert sorted(os.listdir(folder)) == sorted([manifest['database']['file'], manifest['uploads']['file'],
                                                 manifest['manifest']])  # no plaintext left behind

    # Key rotated: the old key restores through BACKUP_PREVIOUS_KEYS
    monkeypatch.setenv('BACKUP_ENCRYPTION_KEY', new_key)
    monkeypatch.setenv('BACKUP_PREVIOUS_KEYS', old_key)
    report = restore_service.restore_backup(str(folder / manifest['manifest']), pg_databases['target'],
                                            uploads_target=str(tmp_path / 'restored'))
    assert report['ok'] and report['encrypted'] and report['signed']
    assert report['row_counts'] == manifest['row_counts']
    assert (tmp_path / 'restored' / 'attachments' / '1' / 'receipt.pdf').read_bytes() == b'%PDF-1.7 secret receipt'

    # Without the key nothing is restored
    monkeypatch.delenv('BACKUP_PREVIOUS_KEYS')
    with pytest.raises(RestoreError, match='no configured backup key'):
        restore_service.restore_backup(str(folder / manifest['manifest']), pg_databases['target'])
