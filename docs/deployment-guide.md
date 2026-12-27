# Deployment guide

How to install the system on a production server and how to update it. Daily
operations (backups, restore, rollback, jobs, monitoring) are covered in
[operations-runbook.md](operations-runbook.md).

## 1. Server requirements

| | Minimum |
|---|---|
| OS | Linux (Ubuntu 22.04/24.04 LTS or Debian 12) |
| CPU / RAM | 2 vCPU, 4 GB (the frontend build needs about 2 GB) |
| Disk | 20 GB free, plus about 3 × (database dump + attachments) × retention days for `./backups` |
| Software | Docker Engine with the Compose v2 plugin (`docker compose version`), git, curl, python3 |
| Network | Ports 80/443 open (Prometheus listens on 127.0.0.1:9090 only); outbound SMTP for alerts and password reset e-mails |
| Off-site storage | Object storage or a second site for encrypted backup copies (runbook, section 3.4) |

Services (from `docker-compose.prod.yml`): `nginx` (TLS and the built
frontend), `backend` (gunicorn), `postgres` (15), `redis` (Celery broker,
rate limits and sessions), `celery` (worker), `celery-beat` (scheduler) and
`monitoring` (Prometheus).

## 2. Prepare the configuration

```bash
sudo mkdir -p /opt/ngo-accounting /opt/backups && sudo chown "$USER" /opt/ngo-accounting /opt/backups
git clone -b main <repository-url> /opt/ngo-accounting && cd /opt/ngo-accounting
cp .env.production.example .env && chmod 600 .env
```

Fill in `.env`. Every `CHANGE_ME` must be replaced. Generate the secrets on
the server and never reuse values from another environment:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"      # SECRET_KEY, JWT_SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"      # DB_PASSWORD, REDIS_PASSWORD, METRICS_TOKEN
python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"  # TWO_FACTOR_ENCRYPTION_KEY
```

| Variable | Why it matters |
|---|---|
| `SECRET_KEY`, `JWT_SECRET_KEY` | The app refuses to start in production with weak or default values |
| `DB_PASSWORD`, `REDIS_PASSWORD` | Used by compose for the database and Redis |
| `TWO_FACTOR_ENCRYPTION_KEY` | Encrypts two-factor secrets. **Keep a sealed copy**: without it, restored two-factor secrets cannot be read |
| `CORS_ORIGINS`, `FORCE_HTTPS`, `JWT_COOKIE_SECURE` | Set `FORCE_HTTPS=true` once the certificate is in place; keep `JWT_COOKIE_SECURE=true` |
| `MAIL_*`, `ORG_EMAIL`, `FRONTEND_URL` | Password reset e-mails (links start with `FRONTEND_URL`) and alerts: failed backup checks and restore drills, grants ending soon |
| `BACKUP_RETENTION_DAYS`, `BACKUP_INTERVAL_HOURS`, `BACKUP_MAX_AGE_HOURS` | Backup retention and RPO (runbook, section 2) |
| `BACKUP_ENCRYPTION_KEY`, `BACKUP_PREVIOUS_KEYS`, `BACKUP_REQUIRE_ENCRYPTION` | Backup encryption and manifest signing (Phase 8). Generate the key before the first deploy and keep two copies off the server: without it the backups cannot be restored (runbook, section 3.5) |
| `RESTORE_DRILL_DATABASE_URL` | Weekly restore drill into a dedicated database (runbook, section 5.1) |
| `METRICS_TOKEN` | Turns `/metrics` on; Prometheus uses it |
| `SENTRY_DSN` | Optional error tracking |
| `SYSTEM_TASK_USERNAME` | The user scheduled jobs (depreciation) act as |
| `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DATABASE_URL` | Recommended: the application connects as a least-privilege role instead of the superuser `ngo_user` ([security-guide.md](security-guide.md) section 6.4). Leave empty for the first installation, set them once the role exists |

`docker-compose.prod.yml` passes the variables to the backend, the worker and beat through one shared
block (`x-app-environment`). Check the result with `docker compose -f docker-compose.prod.yml config`.

In `scripts/deploy-production.sh`, set `REPO_URL`, `DOMAIN` and `BRANCH`.

## 3. First installation

```bash
scripts/deploy-production.sh install            # or: install v1.0.0  (a tag or commit)
```

This runs the prerequisites check, then:

1. builds the frontend into `./frontend/build`, then the images;
2. starts the services;
3. runs `python database_setup.py create`, which builds the schema with the
   migrations and creates the roles, currencies, chart of accounts, settings
   and the first administrator. **The administrator password is printed once**;
4. runs the health checks;
5. sets up the TLS certificate (Let's Encrypt for `DOMAIN`), the Prometheus
   configuration, log rotation and the `ngo-accounting` systemd unit.

Then:

1. Point DNS to the server, set `FORCE_HTTPS=true` in `.env` and run `docker compose -f docker-compose.prod.yml up -d`.
2. Sign in as the administrator. A generated password must be changed at
   this first sign-in. Enable two-factor authentication. Require it for the Administrator and Financial Manager
   roles (User Management page, roles tab).
3. Organization settings: name, base currency, fiscal year, depreciation posting mode.
4. Create the users (one per person, never shared), assign roles and data scope.
5. Load the opening balances (see [parallel-run.md](parallel-run.md), section 2).
6. Set up the off-site backup copy and `RESTORE_DRILL_DATABASE_URL`
   (runbook, sections 3.4 and 5.1), then run a first restore drill:
   `docker compose -f docker-compose.prod.yml exec backend python scripts/restore_drill.py`
   (it reads `RESTORE_DRILL_DATABASE_URL` from the container's environment).

7. Create the least-privilege database role and set `APP_DB_USER`,
   `APP_DB_PASSWORD` and `APP_DATABASE_URL` ([security-guide.md](security-guide.md)
   section 6.4), then `scripts/deploy-production.sh deploy`: it grants the
   role access after the migrations.

Before go-live, also do the hardening checklist in [security-guide.md](security-guide.md).

## 4. Updating

```bash
scripts/deploy-production.sh deploy v1.1.0      # a tag, a commit or origin/main (default)
```

What the script does:

1. records the running release (commit and database revision) in
   `/opt/backups/releases/<stamp>.env` and takes an online backup. If the
   backup fails, nothing changes;
2. checks out the requested version, builds the frontend and the images, and
   restarts the services;
3. runs `python database_setup.py upgrade`, which only applies new migrations
   and never runs `create` or `reset` on existing data;
4. runs the health checks. If they fail and the schema did not change, it
   rolls back to the recorded commit automatically. If the schema changed, it
   stops and leaves the decision to you (runbook, section 6).

Before an update:

* Read the release notes, and the "Upgrading to Phase N" section of the README
  when there is one. Some versions need a one-off step such as
  `python database_setup.py sync-roles`.
* Schedule updates outside working hours and not during month-end closing.
* After an update: `scripts/deploy-production.sh status`, then a quick check
  by an accountant (sign in, open the trial balance).

## 5. Rolling back

```bash
scripts/deploy-production.sh rollback                 # code only
scripts/deploy-production.sh rollback --with-schema   # code + schema downgrade (backup first)
```

See the runbook, section 6, for when to use which, and when to fix forward or
restore instead.

## 6. Development and test environments

* Development: `docker compose up` (docker-compose.yml), or the manual setup in the README.
* Training: a separate database loaded with
  `python scripts/seed_training_data.py --database-url <training db> --reset`
  (see [training-plan.md](training-plan.md)). The script refuses to run
  against production.
