#!/usr/bin/env python
"""Restore one backup into a NEW, EMPTY PostgreSQL database and verify it.

    export RESTORE_TARGET_DATABASE_URL=postgresql://user:pass@host/ngo_restored
    python scripts/restore_backup.py backups/backup_20261225_013000.json [--uploads-target /srv/uploads_restored]

The target comes from RESTORE_TARGET_DATABASE_URL (or --target), so the
password does not have to appear in the process list or the shell history.

The tool never overwrites data: it refuses a target database that has tables
and an uploads folder that is not empty. Checksums are checked before
anything is restored; afterwards the schema revision, row counts and posted
ledger totals are compared with the manifest. Exit code 0 = restored and
verified. Switching the application to the restored database is a separate,
deliberate step (docs/operations-runbook.md, "Restore").

    python scripts/restore_backup.py --list [--folder backups]

lists the backups and the health of the newest one.

Encrypted backups (Phase 8) need the key they were made with in
BACKUP_ENCRYPTION_KEY or BACKUP_PREVIOUS_KEYS; the manifest signature is
checked first. While a key is configured, an unsigned manifest is refused;
--allow-unsigned accepts one made before encryption was turned on.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.backup_service import list_backups  # noqa: E402
from services.restore_service import RestoreError, backup_health, restore_backup  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('manifest', nargs='?', help='backup_<stamp>.json (or the .dump next to it)')
    parser.add_argument('--target', default=os.environ.get('RESTORE_TARGET_DATABASE_URL'),
                        help='URL of the new, empty database (default: RESTORE_TARGET_DATABASE_URL)')
    parser.add_argument('--uploads-target', help='empty folder for the attachments')
    parser.add_argument('--allow-unsigned', action='store_true',
                        help='accept an unsigned manifest (a backup made before encryption was enabled)')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--folder', default=None)
    args = parser.parse_args(argv)

    if args.list:
        entries = [{'file': b['file'], 'created_at': (b['manifest'] or {}).get('created_at'),
                    'revision': (b['manifest'] or {}).get('alembic_revision')} for b in list_backups(args.folder)]
        print(json.dumps({'backups': entries, 'health': backup_health(args.folder)}, indent=2))
        return 0
    if not args.manifest or not args.target:
        parser.error('a manifest and a target (RESTORE_TARGET_DATABASE_URL or --target) are required, or use --list')
    try:
        report = restore_backup(args.manifest, args.target, uploads_target=args.uploads_target,
                                allow_unsigned=args.allow_unsigned)
    except RestoreError as error:
        print(f'Restore failed: {error}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
