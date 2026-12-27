#!/usr/bin/env python
"""Restore drill from the command line.

    RESTORE_DRILL_DATABASE_URL=postgresql://user:pass@host/ngo_drill \
    python scripts/restore_drill.py [--folder backups] [--uploads uploads] \
        [--no-backup] [--report docs/restore-drills.md]

The drill database comes from RESTORE_DRILL_DATABASE_URL and the source from
DATABASE_URL (--target and --source override them), so passwords need not
appear on the command line.

Takes a fresh backup of --source (unless --no-backup), restores the newest
backup into --target (which is EMPTIED first: give it a database used for
nothing else), verifies it and prints the report as JSON. With --report the
markdown summary is appended to that file. Exit code 0 = passed.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.backup_service import BackupError  # noqa: E402
from services.restore_drill import report_markdown, run_drill  # noqa: E402
from services.restore_service import RestoreError  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--target', default=os.environ.get('RESTORE_DRILL_DATABASE_URL'), required=False)
    parser.add_argument('--source', default=os.environ.get('DATABASE_OWNER_URL') or os.environ.get('DATABASE_URL'))
    parser.add_argument('--folder', default=None, help='backup folder (default BACKUP_FOLDER or ./backups)')
    parser.add_argument('--uploads', default=os.environ.get('UPLOAD_FOLDER'), help='attachments folder to back up')
    parser.add_argument('--no-backup', action='store_true', help='restore the newest existing backup')
    parser.add_argument('--report', help='append the markdown summary to this file')
    args = parser.parse_args(argv)
    if not args.target:
        parser.error('--target (or RESTORE_DRILL_DATABASE_URL) is required')
    try:
        report = run_drill(args.target, args.source, folder=args.folder, upload_folder=args.uploads,
                           make_new_backup=not args.no_backup)
    except (BackupError, RestoreError) as error:
        print(f'Drill failed: {error}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    if args.report:
        with open(args.report, 'a', encoding='utf-8') as handle:
            handle.write('\n' + report_markdown(report))
    return 0 if report.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
