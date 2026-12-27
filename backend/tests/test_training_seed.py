# backend/tests/test_training_seed.py
"""The training dataset (Phase 6) loads through the real API and workflow."""
import os
import sqlite3
import subprocess
import sys

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts', 'seed_training_data.py')


def _run(*args, env=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=600,
                          env={**os.environ, **(env or {})})


def test_training_data_loads_users_and_workflow_states(tmp_path):
    db_file = tmp_path / 'training.db'
    result = _run('--database-url', f'sqlite:///{db_file.as_posix()}', '--reset')
    assert result.returncode == 0, result.stderr[-2000:]
    assert 'Shared training password (shown once)' in result.stdout
    with sqlite3.connect(db_file) as connection:
        users = {row[0] for row in connection.execute("SELECT username FROM users WHERE username LIKE 'train.%'")}
        states = dict(connection.execute('SELECT status, COUNT(*) FROM journal_entries GROUP BY status'))
    assert len(users) == 7
    assert states == {'posted': 2, 'draft': 1, 'submitted': 1}

    # A second run without --reset refuses to add to existing books
    again = _run('--database-url', f'sqlite:///{db_file.as_posix()}')
    assert again.returncode != 0 and 'already has journal entries' in (again.stderr + again.stdout)


def test_training_data_is_never_loaded_in_production(tmp_path):
    result = _run('--database-url', f"sqlite:///{(tmp_path / 'x.db').as_posix()}", env={'FLASK_ENV': 'production'})
    assert result.returncode != 0 and 'never loaded there' in result.stderr
    remote = _run('--database-url', 'postgresql://u:p@db.example.org/ngo')
    assert remote.returncode != 0 and 'not local' in remote.stderr
