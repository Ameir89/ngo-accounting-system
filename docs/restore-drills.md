# Restore drill log

Each restore drill is recorded here: the automatic weekly drill when it
fails, and every manual or off-site drill. The procedure is in
[operations-runbook.md](operations-runbook.md), section 5. Command:

```bash
# RESTORE_DRILL_DATABASE_URL = the drill database, DATABASE_URL = the source
python scripts/restore_drill.py [--folder <backups>] [--uploads <uploads folder>] [--no-backup] \
    --report docs/restore-drills.md
```

A drill passes only when the restored database has the backup's schema
revision, the same row counts in the key tables, the same posted ledger totals
(debit = credit), and the same number of attachments.

## Reference drill (development, 2026-12-25)

Environment: a developer workstation (Windows, Docker). PostgreSQL 16 server
in a container, PostgreSQL 18 client tools. Data: the benchmark ledger from
`scripts/benchmark_reports.py` (100,000 posted lines, 50,000 entries, 40
grants and projects), plus 3 attachment files.

| Run | Backup (s) | Verify (s) | Restore (s) | Check (s) | Uploads (s) | RTO total (s) | Result |
|---|---|---|---|---|---|---|---|
| 1 | 1.57 | 0.01 | 3.15 | 0.12 | 0.02 | 3.37 | passed |
| 2 | 1.94 | 0.01 | 3.02 | 0.11 | 0.01 | 3.20 | passed |
| 3 | 1.67 | 0.01 | 3.34 | 0.10 | 0.01 | 3.53 | passed |

* Dump size: 2.9 MB (custom format, compressed). Uploads archive: 60 KB.
* Verified each time: revision `0008`; row counts of the 12 key tables
  (journal_entry_lines 100,000, journal_entries 50,000, accounts 46, ...);
  posted debit = credit = 124,937,008.40; 3 attachments.
* RPO at drill time: 0 h, because each drill took a fresh backup.
* Restore method: `pg_restore | psql` (client 18 newer than server 16; see runbook 4.3).

Also checked during this drill:

| Check | Result |
|---|---|
| Restore into a database that already has tables | Refused: "The target database is not empty" (exit 2) |
| Dump with one byte appended | Refused before restoring: "checksum mismatch" (exit 2). `--list` health shows the same problem |
| pg_restore 16 reading a dump made by pg_dump 18 | Fails in PostgreSQL itself ("unsupported version (1.16) in file header"). The restore now stops earlier with a clear message, from the pg_dump version in the manifest |
| pg_restore 18 directly into server 16 | Fails ("SET transaction_timeout"). Handled by the psql path |
| Direct `pg_restore` path with matching tools (16 into 16) | Restored all 100,000 lines at revision 0008 |

These numbers are for a small development dataset on a workstation. They
show that the procedure works. They do not give the production RTO: repeat
the drill on the production server (weekly job) and off-site (quarterly)
with real data, and record the results below.

## Production and off-site drills

| Date | Type (weekly / manual / off-site) | Backup | Data size | RTO total | Result | Problems | Done by | Approved (Financial Manager) |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |
