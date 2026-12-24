# backend/tests/test_backup.py
"""Database backup: no shell, no password on the command line, safe retention."""
import os
import subprocess
import time

import pytest

from services import backup_service
from services.backup_service import BackupError, run_database_backup

PG_URL = 'postgresql://ngo_user:s3cr3t%3Bpass@db.internal:5433/ngo_db'


@pytest.fixture
def fake_pg_dump(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        output = next(arg.split('=', 1)[1] for arg in command if arg.startswith('--file='))
        with open(output, 'wb') as handle:
            handle.write(b'PGDMP')
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(backup_service.shutil, 'which', lambda name: '/usr/bin/pg_dump')
    monkeypatch.setattr(backup_service.subprocess, 'run', fake_run)
    return calls


def test_pg_dump_runs_without_shell_and_password_in_env(fake_pg_dump, tmp_path):
    result = run_database_backup(PG_URL, folder=str(tmp_path), retention_days=30)
    command, kwargs = fake_pg_dump[0]
    assert isinstance(command, list) and kwargs.get('shell') in (None, False)
    assert 's3cr3t' not in ' '.join(command)
    assert kwargs['env']['PGPASSWORD'] == 's3cr3t;pass'
    assert command[-1] == 'ngo_db'
    assert '--host=db.internal' in command and '--port=5433' in command and '--username=ngo_user' in command
    assert result['file'].startswith('backup_') and result['size_bytes'] == 5


def test_retention_only_removes_own_old_backups(fake_pg_dump, tmp_path):
    old = time.time() - 40 * 86400
    for name in ('backup_20200101_000000.dump', 'important.sql', 'backup_notes.txt'):
        path = tmp_path / name
        path.write_text('x')
        os.utime(path, (old, old))
    result = run_database_backup(PG_URL, folder=str(tmp_path), retention_days=30)
    assert result['removed_old'] == 1
    assert sorted(p.name for p in tmp_path.iterdir() if p.name != result['file']) == \
        ['backup_notes.txt', 'important.sql']


def test_failed_dump_leaves_no_partial_file(monkeypatch, tmp_path):
    monkeypatch.setattr(backup_service.shutil, 'which', lambda name: '/usr/bin/pg_dump')

    def failing_run(command, **kwargs):
        open(next(a.split('=', 1)[1] for a in command if a.startswith('--file=')), 'wb').close()
        raise subprocess.CalledProcessError(1, command, stderr=b'pg_dump: error: authentication failed')

    monkeypatch.setattr(backup_service.subprocess, 'run', failing_run)
    with pytest.raises(BackupError, match='authentication failed'):
        run_database_backup(PG_URL, folder=str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_non_postgres_database_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(backup_service.shutil, 'which', lambda name: '/usr/bin/pg_dump')
    with pytest.raises(BackupError, match='only supported for PostgreSQL'):
        run_database_backup('sqlite:///x.db', folder=str(tmp_path))


def test_backup_endpoint_reports_failure_cleanly(client, login, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///:memory:')
    response = client.post('/api/v1/data-exchange/backup/database', headers=login('admin'))
    assert response.status_code == 503
    assert 'Database backup failed' in response.get_json()['message']
    assert client.post('/api/v1/data-exchange/backup/database', headers=login('manager')).status_code == 403
