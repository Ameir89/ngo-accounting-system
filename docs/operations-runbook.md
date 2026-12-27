# Operations runbook

For the people who run the production system: backups and restores (RPO/RTO),
rollback, scheduled jobs, monitoring and incidents. Installation and updates
are in [deployment-guide.md](deployment-guide.md); security settings are in
[security-guide.md](security-guide.md).

All commands run on the production server from `/opt/ngo-accounting`. They are
shortened with:

```bash
alias dc='docker compose -f docker-compose.prod.yml'
```

## 1. Where the data is

| Data | Location | In the backup |
|---|---|---|
| Ledger, master data, users, audit log | PostgreSQL volume `postgres_data` (database `ngo_accounting`) | `backup_<stamp>.dump` |
| Attachments (invoices, receipts) | `./uploads/attachments` (mounted at `/app/uploads`) | `backup_<stamp>_uploads.tar.gz` |
| Checksums, row counts, ledger totals, schema revision | (written at backup time) | `backup_<stamp>.json` (the manifest) |
| Secrets | `.env` (never in git, never in backups) | **No**: keep a sealed copy, see section 3.4 |
| Logs | `./logs` | No |

## 2. Recovery objectives (RPO / RTO)

| | Target (to be approved by the Financial Manager) | How it is met | Measured |
|---|---|---|---|
| **RPO**: data that may be lost | 24 h (default), 6 h with `BACKUP_INTERVAL_HOURS=6` | Scheduled backup every `BACKUP_INTERVAL_HOURS` (default 01:30 UTC daily); daily check alerts when the newest backup is older than `BACKUP_MAX_AGE_HOURS` (26 h) | Backup of 100k ledger lines: 1.6–1.9 s, 2.9 MB (see [restore-drills.md](restore-drills.md)) |
| **RTO (technical)**: verified database back from a backup | 1 h | `scripts/restore_backup.py`: checksum check, restore into a new database, verification | 3.2–3.5 s for 100k lines (development reference drill) |
| **RTO (full)**: users working again after losing the server | 4 h | New server from [deployment-guide.md](deployment-guide.md) + off-site backup + restore + rename | Has to be timed in the first off-site drill (section 5.2) |

The technical restore time grows roughly in line with the dump size. Measure
it again on real data during the parallel run, and whenever the database has
grown by about ten times.

Transactions entered after the last backup are lost in a disaster. They must be
re-entered from the source documents, so the attachments are backed up too.
Lower the RPO (`BACKUP_INTERVAL_HOURS`) if re-entering a day of work is not
acceptable.

## 3. Backups

### 3.1 What a backup is

`services/backup_service.create_backup()`:

1. opens a `REPEATABLE READ` transaction and exports its snapshot;
2. reads the row counts of the key tables, the posted ledger totals (base
   debit = credit) and the Alembic revision **in that snapshot**;
3. runs `pg_dump --format=custom --snapshot=<id>`, so the dump holds exactly
   the data counted in step 2. The database stays online and nothing is
   locked;
4. archives `uploads/attachments`;
5. with `BACKUP_ENCRYPTION_KEY` set (Phase 8), encrypts the dump and the
   archive in place (AES-256-GCM; the plaintext dump is deleted);
6. writes the manifest `backup_<stamp>.json` with the SHA-256 of both files (as
   stored, so encrypted), the pg_dump/server versions, and, when encrypted,
   the `key_id` and an HMAC-SHA256 signature.

Retention (`BACKUP_RETENTION_DAYS`) deletes only files this service created:
the dump, its manifest and its uploads archive.

### 3.2 When backups run

| Trigger | How |
|---|---|
| Schedule (Celery beat) | `daily-backup`, every `BACKUP_INTERVAL_HOURS` |
| Before every deploy and every schema rollback | `scripts/deploy-production.sh` runs `python database_setup.py backup` |
| On demand | `dc exec backend python database_setup.py backup`, or `POST /api/v1/data-exchange/backup/database` (administrator) |

### 3.3 Checking backups

* **Daily 07:00 UTC** `verify-backups` job: alerts by e-mail (`MAIL_*`,
  `ORG_EMAIL`) if there is no backup, if the newest one is older than
  `BACKUP_MAX_AGE_HOURS`, if a checksum or the manifest signature does not
  match, or (with `BACKUP_REQUIRE_ENCRYPTION=true`) if it is not encrypted.
* **API**: `GET /api/v1/data-exchange/backups` (administrator) lists the backups and their health.
* **Command line**: `dc exec backend python scripts/restore_backup.py --list`.

### 3.4 Off-site copy (required)

`./backups` is on the same server as the database, so it does not survive the
loss of that server. Copy it off the server every day, encrypted, for example
with restic to object storage:

```bash
# /etc/cron.d/ngo-offsite  (03:00, after the 01:30 backup)
0 3 * * * deploy  restic -r s3:https://<storage>/ngo-backups --password-file /root/.restic-pass backup /opt/ngo-accounting/backups && restic -r s3:https://<storage>/ngo-backups --password-file /root/.restic-pass forget --keep-daily 30 --keep-monthly 12 --prune
```

* The backups hold all the organization's financial data and the users'
  password hashes. With `BACKUP_ENCRYPTION_KEY` they are already encrypted
  when they leave the server; restic's own encryption adds a second layer.
  Limit access to the off-site storage all the same.
* **Never store `BACKUP_ENCRYPTION_KEY` with the backups.** Keep it in two
  places off the server (section 3.5).
* Keep a sealed copy of `.env` (and of `TWO_FACTOR_ENCRYPTION_KEY` in
  particular) in the organization's password manager. Without that key, the
  restored users' two-factor secrets cannot be read, and two-factor
  authentication has to be reset for everyone.
* `chmod 700 /opt/ngo-accounting/backups`.

### 3.5 Backup encryption key (Phase 8)

```bash
# Create the key once and put it in .env (BACKUP_ENCRYPTION_KEY=...), then in the password manager
python3 -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
# Check: the next backup's manifest has "encryption" and "signature"
dc exec backend python database_setup.py backup
```

* **Lost key = lost backups.** Keep two copies off the server (password
  manager and a sealed copy with the director or the board).
* **Rotation** (yearly, when someone who knew it leaves, or if it may have
  leaked): put the old value in `BACKUP_PREVIOUS_KEYS` (comma-separated), the
  new one in `BACKUP_ENCRYPTION_KEY`, `dc up -d backend celery celery-beat`.
  New backups use the new key; older ones still restore. Remove an old key
  once the last backup made with it has passed retention, both locally and
  off-site.
* Backups made **before** the key was set are unsigned. While a key is
  configured they restore only with `--allow-unsigned`; use it only for a
  backup you know predates encryption.

## 4. Restore

`scripts/restore_backup.py` **never overwrites a database**. It restores only
into a new, empty database and an empty uploads folder. Switching the
application to the restored data is a separate, deliberate step.

### 4.1 Restore on the same server (database damaged, data deleted by mistake)

```bash
# 1. Choose the backup (newest first) and check its health
dc exec backend python scripts/restore_backup.py --list

# 2. Restore into a NEW database and verify it (checksums, schema revision,
#    row counts, posted debit = credit). Exit code 0 = verified.
dc exec postgres createdb -U ngo_user ngo_restored
# The target URL is passed as an environment variable, not as an argument,
# so the password stays out of the process list and the shell history
dc exec -e RESTORE_TARGET_DATABASE_URL="postgresql://ngo_user:$(grep '^DB_PASSWORD=' .env | cut -d= -f2-)@postgres:5432/ngo_restored" \
    backend python scripts/restore_backup.py /app/backups/backup_<stamp>.json \
    --uploads-target /app/uploads/restored_<stamp>
```

The JSON report shows the timings (`rto_seconds`), the counts and the totals.
Keep it with the incident record.

Before switching, check the restored data. A Financial Manager or accountant
compares the trial balance of `ngo_restored` with the last trial balance they
trust. To do that, start a temporary backend pointed at it, or compare the
manifest totals.

```bash
# 3. Switch: stop writers, keep the damaged database under another name
dc stop backend celery celery-beat
dc exec postgres psql -U ngo_user -d postgres -c "ALTER DATABASE ngo_accounting RENAME TO ngo_accounting_damaged_<date>"
dc exec postgres psql -U ngo_user -d postgres -c "ALTER DATABASE ngo_restored RENAME TO ngo_accounting"

# 4. Attachments: keep the current folder, put the restored one in place
sudo mv uploads/attachments uploads/attachments_damaged_<date>
sudo mv uploads/restored_<stamp>/attachments uploads/attachments

# 5. Start and check. A restore does not carry grants (pg_restore
#    --no-privileges): with a least-privilege application role (APP_DB_USER,
#    security guide 6.4), grant it access to the restored database first
dc start backend celery celery-beat
dc exec backend python database_setup.py grant-app-role ngo_app   # only with APP_DB_USER set
dc exec backend python database_setup.py status     # revision = head, no drift
curl -fsSk https://localhost/api/v1/health
```

6. Tell the users which date and time the data was restored to. Ask them to
   re-enter, from the source documents, what they posted after that time. The
   audit log of the damaged database (`ngo_accounting_damaged_<date>`, table
   `audit_logs`) lists those transactions. Drop the damaged database only after
   the Financial Manager agrees, and not within 30 days.

If the backup was made by **older code**, its schema revision is below head.
After step 5, run `dc exec backend python database_setup.py upgrade`.

### 4.2 Restore after losing the server

1. Build a new server with [deployment-guide.md](deployment-guide.md) and use the sealed `.env`.
   Deploy the same version that was running. The release records in
   `/opt/backups/releases` are lost with the server, so check the
   `alembic_revision` in the manifest.
2. Copy the newest backup set (`.dump`, `.json`, `_uploads.tar.gz`) from the off-site storage into `./backups`.
   The sealed `.env` must hold the `BACKUP_ENCRYPTION_KEY` the set was made with (its `key_id` is in the
   manifest), or that key must be in `BACKUP_PREVIOUS_KEYS`.
3. Restore as in 4.1, steps 2 to 5. On a fresh install, `ngo_accounting` holds only the setup data, so rename it away first.
4. Re-point DNS, then check that HTTPS works and that users can sign in.

### 4.3 PostgreSQL client versions

Both points below were found in the first restore drill:

* `pg_restore` cannot read a dump made by a **newer** `pg_dump` ("unsupported
  version (1.16) in file header"). The manifest records the pg_dump version,
  and the restore stops with a clear message if the tools are older. Restore
  with the backend image, which uses the same tools that made the backup.
* `pg_restore` 17 and later send `SET transaction_timeout`, which a PostgreSQL
  15 or 16 server rejects. The production server is `postgres:15`, while the
  backend image's Debian client can be newer. `restore_backup` detects this
  and streams the SQL through `psql` without that one setting. The report
  shows `"method": "pg_restore | psql"`.

## 5. Restore drills

### 5.1 Weekly automatic drill

With `RESTORE_DRILL_DATABASE_URL` set, the `weekly-restore-drill` job (Sunday
03:00 UTC) runs every week. It empties that database, restores the newest
backup into it, verifies it, and e-mails an alert if anything fails. One-time
setup:

```bash
dc exec postgres createdb -U ngo_user ngo_restore_drill
# .env: RESTORE_DRILL_DATABASE_URL=postgresql://ngo_user:<DB_PASSWORD>@postgres:5432/ngo_restore_drill
dc up -d celery celery-beat
```

The job refuses to run against the application database. Never point it at a
database that holds anything else.

### 5.2 Quarterly manual drill (off-site)

This drill tests what the weekly job cannot: that the off-site copy is usable
and how long a full recovery takes with people involved.

1. On a machine that is **not** the production server, install Docker and the repository.
2. Fetch the newest backup set from the off-site storage and time it.
3. Start `postgres:15`, set `RESTORE_DRILL_DATABASE_URL` to the drill database, and run
   `python scripts/restore_drill.py --folder <backups> --no-backup --report docs/restore-drills.md`.
4. Record the total time, from "decision to restore" to "verified database",
   in [restore-drills.md](restore-drills.md). Record problems and who took
   part. The Financial Manager signs the entry.

## 6. Rollback

Every deploy writes a release record to `/opt/backups/releases/<stamp>.env`,
and `last` points to the newest one. A record holds the commit that was
running, the database revision and the backup taken just before.

| Situation | Action |
|---|---|
| Health checks fail after a deploy that **did not change the schema** | Automatic: the deploy script checks out the previous commit, rebuilds and checks again |
| Problem found after the deploy, schema unchanged | `scripts/deploy-production.sh rollback` |
| Problem found, the deploy **changed the schema**, and little or nothing has been entered since | `scripts/deploy-production.sh rollback --with-schema`: it takes a backup, downgrades the schema to the recorded revision (using the newer code, which has the downgrade steps), then checks out the previous commit. Data in columns or tables added by the newer release is dropped |
| Schema changed and users have entered transactions since | Usually **fix forward** (deploy a corrected version). A downgrade keeps those transactions but drops data only the new release stored. Decide with the Financial Manager |
| Downgrade fails, or the data is damaged | Restore the pre-deploy backup named in the release record (section 4.1). Transactions entered since the deploy must be re-entered |

Useful commands:

```bash
scripts/deploy-production.sh status                  # commit, schema status, backups, rollback target
dc exec backend python database_setup.py status      # current/head revision, pending, drift
dc exec backend python database_setup.py downgrade <revision> --confirm   # manual schema rollback
```

`database_setup.py reset` refuses to run when `FLASK_ENV=production`, unless
`--yes-delete-all-data` is given. Never use it on the live system.

## 7. Scheduled jobs

Run by `celery-beat` and executed by `celery`. Times are UTC.

| Job | When | What | On failure |
|---|---|---|---|
| `daily-backup` | 01:30 daily, or every `BACKUP_INTERVAL_HOURS` | Consistent backup + retention | Next day's `verify-backups` alerts |
| `verify-backups` | 07:00 daily | Age vs `BACKUP_MAX_AGE_HOURS`, checksums | E-mail to `ORG_EMAIL` |
| `weekly-restore-drill` | Sunday 03:00 | Restore + verify into `RESTORE_DRILL_DATABASE_URL` (skipped if unset) | E-mail to `ORG_EMAIL` |
| `monthly-depreciation` | 02:00 on the 1st | Depreciation for the month that ended (draft or posted per settings) | Task error in logs / Sentry |
| `auth-state-cleanup` | Hourly at :15 | Deletes expired sessions, lockouts, reset tokens | Logs |
| `grant-expiry-alerts` | 06:00 daily | E-mails grants ending soon | Logs |

No job deletes audit log rows.

## 8. Monitoring

| What | Where |
|---|---|
| Liveness | `GET /health` and `/api/v1/health` (nginx and Docker health check) |
| Metrics | `GET /metrics` with `Authorization: Bearer <METRICS_TOKEN>`: request counts and latency by route, exceptions, task runs. Prometheus (`monitoring` service) scrapes it with the token the deploy script writes into `monitoring/prometheus.yml`. Its port 9090 is bound to 127.0.0.1 only: use `ssh -L 9090:localhost:9090 <server>` |
| Errors | Sentry when `SENTRY_DSN` is set; each 500 response carries a reference that is also in the logs |
| Logs | `./logs` and `dc logs <service>`, JSON lines with `request_id` (`LOG_FORMAT=json`) |
| Backups | Section 3.3 |

Suggested alerts: 5xx rate above 1 % for 5 minutes, p95 latency of report
routes above 2 s, no successful `daily_backup` task in 26 h, and disk usage of
`./backups` above 80 %.

## 9. Accounts and access (Phase 7)

| Task | How |
|---|---|
| A user is locked out (5 failed logins on the account, 15 minutes) | User Management: «Unlock account», or `POST /api/v1/users/<id>/unlock`. If the user did not make the attempts, treat it as a suspected attack: check `LOGIN_FAILED` in the audit log and the `ngo.security` log for the source IPs |
| An office address is blocked (20 failures from one IP, 30 minutes) | Wait, or delete the row for that IP from `ip_lockouts` (`dc exec postgres psql -U ngo_user -d ngo_accounting -c "DELETE FROM ip_lockouts WHERE ip_address = '<ip>'"`) after checking the failures are typos |
| A user forgot their password | The «Forgot your password?» link (needs `MAIL_*` and `FRONTEND_URL`), or User Management «Reset Password»: the temporary password must be changed at the next login |
| Rotate the 2FA encryption key | [Security guide](security-guide.md) section 6.3: `TWO_FACTOR_PREVIOUS_KEYS`, then `dc exec backend python database_setup.py rotate-2fa-key` |
| Set up the least-privilege database role | Security guide section 6.4. After any restore or new database: `dc exec backend python database_setup.py grant-app-role ngo_app` |
| A reversal is waiting | Reversals are created *submitted*; another user with `journal_post` (and `journal_approve` above the threshold) posts them from Journal Entries |

## 10. Incident quick reference

| Incident | First steps |
|---|---|
| Site down | `dc ps`, `dc logs --tail=200 backend nginx`, `curl -k https://localhost/api/v1/health`; if right after a deploy, see section 6 |
| Wrong or missing financial data | Stop: do not "fix" by hand in SQL. Find the change in the audit log, then decide between a correcting entry and a restore (4.1) |
| Backup alert | Run `restore_backup.py --list`, check disk space, run `dc exec backend python database_setup.py backup` and read the error. "signature is invalid" means a manifest was changed: treat the backup folder as tampered with (security guide 14.2) |
| Suspected account compromise | See [security-guide.md](security-guide.md): revoke the user's sessions, reset their two-factor authentication, review the audit log |
| Many accounts locked at once | A guessing attack: see section 9 for the source IPs, block them at the firewall, then unlock the accounts |
| Server lost | Section 4.2 |
