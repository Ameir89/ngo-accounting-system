# README.md
# NGO Accounting System

A comprehensive financial management solution designed specifically for non-governmental organizations, charities, and non-profit entities.

## 🌟 Features

- **Multi-level Chart of Accounts** with hierarchical structure
- **Double-entry bookkeeping** with automated journal entries
- **Multi-currency support** with real-time exchange rates
- **Grant and funding management** with utilization tracking
- **Project-based accounting** with cost center allocation
- **Fixed asset management** with automated depreciation
- **Comprehensive reporting** and analytics
- **Multi-language support** (English/Arabic) with RTL
- **Role-based access control** and audit trails

## 🚀 Quick Start

### Using Docker (Recommended)

```bash
git clone <repository-url>
cd ngo-accounting-system
cp .env.production.example .env   # then replace every CHANGE_ME value
docker-compose up -d
docker-compose exec backend python database_setup.py create
```

### Manual Setup

```bash
# Backend
cd backend
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r ../requirements.txt      # development and tests: ../requirements-dev.txt
python database_setup.py create
python app.py

# Frontend
cd frontend
npm install
npm start
```

## 🌐 Access

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:5000
- **Initial Login**: username `admin`. The password is taken from `ADMIN_PASSWORD` when running `database_setup.py`,
  or a random one is generated and printed once. Change it after the first login.

## 🔐 Configuration & upgrades

- Copy `.env.production.example` and replace every `CHANGE_ME`. In production the backend refuses to
  start without strong `SECRET_KEY` / `JWT_SECRET_KEY` values.
- Behind nginx set `TRUSTED_PROXY_COUNT=1`; set `FORCE_HTTPS=true` only once TLS is in place.
- `CORS_ORIGINS`: comma-separated list of allowed browser origins (not needed when nginx serves the
  frontend and proxies `/api` on the same origin).
- Frontend: set `REACT_APP_API_URL` (e.g. in `frontend/.env.local`) to the backend URL including `/api/v1`.

## 🗄️ Database schema (migrations)

The schema is managed by Alembic revisions in `backend/migrations` (Flask-Migrate); `db.create_all()` is
no longer used to change it.

```bash
cd backend
python database_setup.py upgrade     # apply pending migrations, then report any drift
python database_setup.py check       # compare the database with the models (exit 1 on drift)
python database_setup.py sync-roles  # upgrade + refresh the default role permissions
python database_setup.py cleanup     # delete expired sessions, lockouts and reset tokens
```

- **Upgrading an existing installation** (a database created before migrations existed): back it up, then
  run `python database_setup.py sync-roles`. It detects the missing migration history, creates only the
  new tables, stamps the baseline revision and applies later revisions; existing data is not modified.
  Default roles get the new permissions (`project_update`, `project_delete`, `budget_update`,
  `budget_delete`, `budget_approve`); custom roles are not changed.
- **Changing the schema**: edit `models.py`, then `flask --app app.py db revision --autogenerate -m "..."`,
  review the generated file (name constraints, PostgreSQL enums), and commit it. A test fails if the
  models and the migrations disagree.
- Budgets follow draft → submitted → approved. Only drafts can be edited or deleted, and whoever created or
  submitted a budget cannot approve it. Budgets that existed before the upgrade start as drafts.

## 📒 Accounting controls

Every journal entry, whether manual, a reversal, depreciation, revaluation, year-end closing or an import,
reaches the books through one service (`backend/services/posting_service.py`). It checks the balance in the
transaction currency and in the base currency, rejects inactive or header accounts, and enforces the
period rules below.

**Journal workflow (maker-checker).** Entries go draft → submitted → approved → posted. A rejected entry goes
back to draft with the reviewer's reason. Only drafts can be edited or deleted. Posted entries are never
changed; they are reversed. The person who prepared an entry cannot approve or post it. Entries whose
base-currency total reaches the approval threshold must be approved before they can be posted; smaller
entries can be posted once submitted. Defaults: threshold `0` (every entry needs approval) and segregation
of duties on. Both are set in the organization settings (`journal_approval_threshold`,
`enforce_segregation_of_duties`). Imported entries arrive as drafts and go through the same review.

**Fiscal years and periods.** `POST /api/v1/fiscal-years` creates a year with monthly periods. Each period
is open, closed (it can be reopened) or locked (final). Nothing can be posted into a closed or locked
period, and that includes reversals and automated entries. Once at least one fiscal year exists, every
posting date must fall inside one. Until then, every date is accepted, so existing installations keep
working.

**Year-end close.** `POST /fiscal-years/<id>/close` is refused while entries for the year are still
unposted. It posts a closing entry that zeroes revenue and expense and moves the surplus or deficit to the
closing account (`closing_account_code`, default `3100` Unrestricted Net Assets), then locks every period
of the year. `GET /fiscal-years/<id>/closing-preview` shows the entry before it is posted. The statement
of activities and budget actuals leave closing entries out, so a closed year still reports its own
results.

**Statements.** Accounts carry `is_contra`, `normal_balance`, `statement_classification` (current or
non-current asset or liability, restricted or unrestricted net assets), `functional_class` (program /
management and general / fundraising) and `is_postable`. Values are inherited from the parent account
when not set. The balance sheet shows signed balances: accumulated depreciation and an overdrawn bank
account reduce assets. Revenue less expense not yet closed appears as "Change in net assets", so the
statement balances. Reports are in the base currency of the organization settings.

**Multi-currency.** Every line stores `base_debit` and `base_credit`, its amount times the entry's exchange
rate. A foreign-currency entry without a rate takes the latest stored rate on or before its date. All
reports, budgets and dashboards use the base amounts. A rounding difference of up to 5 cents is placed on
the largest line, so the entry balances in both currencies. The base currency cannot change once entries
are posted. `POST /api/v1/currencies/revaluation` (with `dry_run` for a preview) revalues foreign-currency
asset and liability balances at a date. The difference goes to the FX gain or loss account
(`fx_gain_account_code` / `fx_loss_account_code`, defaults `4400` / `5600`).

**Donor dimensions.** Journal, invoice, voucher and purchase-order lines can carry a grant, a project
activity (`/projects/<id>/activities`) and a budget line.
- A grant tied to a project sets the line's project.
- An expense dated outside the grant period is refused.
- A budget line must belong to an approved budget and use the line's account.
- A grant's actual is the spending tagged with that grant. Untagged spending on its project still counts
  while the project has only one grant, so books kept before tagging still report.

**Accounts payable.** A supplier invoice is recorded as a draft with expense or asset lines. Approval by
another user (`supplier_invoice_approve`) posts Dr lines / Cr accounts payable (`ap_account_code`,
default `2110`). A payment requires a bank account in the invoice currency and posts Dr AP / Cr bank. If
the payment rate differs from the invoice rate, the difference is a realized FX gain or loss.
`GET /api/v1/suppliers/reconciliation/ap` compares the AP balance in the ledger with the open balances
of posted invoices. Invoices recorded before this upgrade have no journal entry; they are listed
separately, and their payments must be recorded as payment vouchers.

**Treasury** (`/api/v1/treasury`):
- Bank accounts are linked one-to-one to ledger accounts.
- Receipt and payment vouchers follow draft → approved by another user (posted), or cancelled.
- Bank statements are imported as a CSV file or as JSON. Matching is automatic (same amount, dates within
  5 days) or manual. The reconciliation report explains the difference between the statement and the
  ledger.
- Staff advances are issued on approval (Dr `1130` Staff Advances / Cr bank). They are settled with
  expense lines and refunds until nothing is left open.

**Budget control.** `GET /budgets/<id>/availability` shows, per line: budgeted, actual, committed (open
approved purchase orders not yet invoiced) and available. When an approved purchase order, invoice,
voucher, advance settlement or journal entry spends against a budget line, `budget_control_mode` decides
what happens: `off`, `warn` (the default; the response carries `budget_warnings`) or `block` (409).
Spending without a budget-line tag is not checked. An approved budget changes only through a revision
that another user approves, or a transfer between lines. Each one adds 1 to the budget's `version`, and
no line can drop below what is already spent or committed.

**Attachments** (`/api/v1/attachments`):
- Files are stored under `UPLOAD_FOLDER/attachments` (default `backend/uploads`) with a random name and a
  SHA-256. Put this folder on a persistent volume and include it in backups.
- Accepted types: pdf, images, office files, csv and txt, up to 10 MB (`MAX_ATTACHMENT_BYTES`).
- `attachment_required_types` (default `supplier_invoice,voucher`) and `attachment_required_threshold`
  (default `0`) decide which documents cannot be approved without an attachment.
- An attachment cannot be deleted once its document is posted.

**Upgrading to these controls** (migrations `0003` and `0004`): run `python database_setup.py sync-roles`.
- Existing posted entries become `posted`, and the rest become drafts.
- Base amounts are filled from each entry's exchange rate.
- Accounts named "Accumulated Depreciation" (or coded 1220) become contra assets.
- Accounts 4400 and 5600 are added if those codes are free.
- Account 1130 Staff Advances is added if the code is free (migration `0004`).
- New permissions: `journal_approve`, `period_read`, `period_manage`, `year_end_close`, `fx_revaluation`,
  `supplier_invoice_approve`, the treasury permissions (`bank_account_*`, `bank_reconcile`, `voucher_*`,
  `advance_*`) and `attachment_read` / `attachment_upload` / `attachment_delete`. The Financial Manager
  role gets all of them. Accountants can prepare vouchers and advances, and both accountants and clerks
  can attach documents.
- Supplier invoices created from now on start as drafts and need lines (or `expense_account_id`).
  Payments need `bank_account_id`, so create the bank accounts first.
- Unposted entries that were waiting to be posted must now be submitted and approved.

## 🤝 Grants, projects, procurement and governance

**Grants** (`/api/v1/grants/<id>/...`):
- *Tranches.* Each grant has planned instalments. Receiving one posts Dr bank / Cr grant revenue
  (`4100`). An `on_award` grant is first recognized in full (Dr `1121` Grants Receivable / Cr revenue),
  and its tranches then collect the receivable. Receipts can never exceed the grant amount.
- *Donor budget.* Categories (for example "Personnel" or "Travel") each have a budget in the grant
  currency, a flexibility % (default 10) and the expense accounts that count against them.
- *Eligibility rules*, for one grant or for all of a donor's grants: `not_allowed`, `max_amount` or
  `max_percent` on an account and its sub-accounts.
- *How the rules are enforced.* They are checked whenever an entry with grant-tagged expense lines is
  posted, whatever document posts it.
  - A rule breach is refused.
  - An account outside the donor budget is refused.
  - Spending over a category budget beyond its flexibility follows `budget_control_mode` (warning or
    refusal).
- *Restricted funds.* Grant revenue is restricted (`donor_restricted` on the account). Spending
  releases it: Dr `4910` / Cr `4920`, through `POST /grants/<id>/release`, or `/grants/release` for
  every open grant. At year end, restricted revenue closes to `3200` restricted net assets and
  everything else to `3100`.
- *Donor financial report.* `GET /grants/<id>/financial-report` (or `?format=csv`) shows budget vs
  actual per category, in grant currency and base currency, with a check that the report total equals
  the ledger.
- *Closeout* (`POST /grants/<id>/closeout`):
  - It refuses while entries tagged with the grant are unposted.
  - It releases what was spent and writes off an award that was never received.
  - It either refunds the unspent balance (Cr `2130` Refundable to Donors) or retains it (released to
    unrestricted).
  - It cancels the remaining planned tranches and closes the grant to postings.

**Projects** (`/api/v1/projects/<id>/...`):
- *Work plan.* Activities have dates, a planned budget, a person responsible, a status and a progress %.
  There are also milestones, a logframe (goal > outcome > output > activity) and indicators with
  baseline, target and dated measurements.
- *Reports.*
  - `progress`: per activity, spending (journal lines tagged with the activity) against its budget, its
    physical progress and the share of its schedule elapsed, with flags (over budget, behind schedule,
    spending ahead of progress).
  - `funding`: the share of each grant and of the organization's own funds.
  - `final-report`.
- *Closure.* A project closes only when every grant on it is closed out and nothing tagged with it is
  pending: no unposted entries, no open purchase orders, no open advances and no open requisitions.
  A closed project takes no postings until it is reopened, which needs a reason.

**Procurement** (`/api/v1/procurement`):
- *The cycle.* Requisition → approval (by someone other than the requester, with a budget check) → RFQ
  with quotations → comparison → award, which creates the purchase order → PO approval → goods receipt
  (GRN) → invoice.
- *Thresholds* set the method and the minimum number of quotations by estimated value. Organization
  rules and the rules of every donor funding the requisition apply, and the strictest wins.
- *Award.* It needs enough valid quotations. Choosing a quotation that is not the lowest needs a written
  justification. A direct purchase order without an RFQ is allowed only where one quotation is enough.
- *Three-way match.* Invoice lines may name the PO line they bill and the quantity. On approval, the
  quantity billed cannot exceed the quantity accepted on goods receipts, and the price cannot exceed the
  PO price by more than `match_tolerance_pct`. When `invoice_po_required_threshold` is set, invoices from
  that amount need a purchase order with linked lines.

**Governance** (`/api/v1/governance`):
- *Organizational units* (branches, offices, departments) form a tree. Users and projects belong to a
  unit.
- *Data scope.* A user with `data_scope = 'unit'` sees only the projects of their unit and the units
  below it, and the grants, budgets, requisitions, orders and journal entries tied to those projects
  (plus entries they prepared). Organization-wide statements and the dashboard return 403 for them.
  Existing users keep `all`.
- *Approval matrix.* Per document type (journal entry, supplier invoice, purchase order, requisition,
  voucher, advance, budget) and amount band, optionally per unit, a rule names the approving role or
  user. The most specific unit wins. Where a type has rules, an amount outside every band is refused.
  Types without rules work as before.
- *Delegation.* A user can delegate their approval authority to another user for dated periods and
  chosen document types. Approvals made under a delegation are audited with the person acted for. A
  delegate can never approve a document prepared by the person they act for.

**Upgrading** (migrations `0005` and `0006`): back up, upgrade, then run `python database_setup.py
sync-roles`.
- Accounts `2130`, `4900` (header), `4910` and `4920` are added if their codes are free.
- **Mark your restricted revenue accounts** (for example `4100` Grant Revenue) as `donor_restricted`. The
  upgrade does not change existing accounts, and releases need a restricted revenue account.
- New permissions:
  - Projects and grants: `project_close`, `mel_update`, `grant_receive`, `grant_closeout`.
  - Procurement: `requisition_read`, `requisition_create`, `requisition_approve`, `rfq_manage`,
    `goods_receipt_create`, `procurement_policy_manage`.
  - Governance: `org_unit_read`, `org_unit_manage`, `approval_rule_read`, `approval_rule_manage`,
    `delegation_manage`.
- New roles: Program Manager and Procurement Officer.
- No approval rules, thresholds or units exist after the upgrade, so behaviour is unchanged until you
  configure them.

## 🛡️ Security, monitoring, background jobs and performance

### Browser sessions: httpOnly cookies with CSRF protection
- Login sets the access and refresh tokens as **httpOnly** cookies (`Secure` and `SameSite=Lax`). The
  refresh cookie is sent only to `/api/v1/auth/`. JavaScript never sees a token, so an XSS bug cannot
  steal one. The tokens are no longer in the login response (`AUTH_TOKENS_IN_BODY=true` brings them back
  for scripts and integrations).
- Every POST/PUT/PATCH/DELETE authenticated by cookie must send the readable `csrf_access_token` cookie in
  the `X-CSRF-TOKEN` header. Refresh sends `csrf_refresh_token`. The frontend does this automatically.
- `Authorization: Bearer` still works for API clients and wins over cookies.
- Access tokens last `JWT_ACCESS_MINUTES` (30) and refresh tokens `JWT_REFRESH_DAYS` (7). Logout clears
  the cookies on the server, even with an expired token.
- **Serve the app over HTTPS.** The cookies are `Secure`, so login does not work over plain HTTP unless
  you set `JWT_COOKIE_SECURE=false` (test installs only). The frontend and API must share a host (nginx
  serves `/` and proxies `/api`), as in `docker-compose.prod.yml`.
- CORS now allows credentials, and therefore only explicit origins (`CORS_ORIGINS`), never `*`.

### Two-factor authentication (TOTP)
- **Setup** (Settings → Security). Scan the QR code with an authenticator app and confirm a code. 10
  single-use recovery codes are then shown once.
- **Login** is two steps: the password, then a 6-digit code or a recovery code (`POST /auth/login/2fa`
  with the short-lived `mfa_token` from the first step).
- **Storage.** Codes cannot be reused. Secrets are encrypted with `TWO_FACTOR_ENCRYPTION_KEY` (a Fernet
  key; production refuses a malformed one). Recovery codes are stored hashed.
- **Requirement per role.** Users → Roles → "Require 2FA" (`PUT /users/roles/<id>/two-factor`). Users of
  that role keep signing in, but get `403 two_factor_setup_required` from every protected endpoint until
  they set it up. The app takes them to the setup screen.
  - **Recommended:** require 2FA for Administrator and Financial Manager.
- **Reset.** An administrator can reset a user's 2FA (lost phone). This also ends their sessions.
- **Key management.**
  - **Set `TWO_FACTOR_ENCRYPTION_KEY` before anyone enables 2FA.** Without it the key is derived from
    `SECRET_KEY`, so rotating `SECRET_KEY` would make every user set up 2FA again.
  - Keep the key in your secret store and back it up: losing it has the same effect.

### Monitoring
- **Request IDs.** Every response carries `X-Request-ID` (nginx can pass its own). Error responses
  contain only that id; the traceback is in the log under the same id. Internal error text is no longer
  sent to clients.
- **Logs.** `LOG_FORMAT=json` writes one JSON line per API request: route template, status, duration and
  user id. Bodies, headers, tokens and query strings are never logged.
- **Prometheus.** `GET /metrics` serves Prometheus metrics with the header
  `Authorization: Bearer <METRICS_TOKEN>`. Without a token the endpoint is off.
  - Metrics: request counts and latency histograms by route template, in-flight requests and
    background task outcomes.
  - The Docker image runs gunicorn with `gunicorn.conf.py` and `PROMETHEUS_MULTIPROC_DIR`, so all
    workers are counted.
- **Sentry.** Set `SENTRY_DSN` to report errors. Cookies, auth and CSRF headers, request bodies, query
  strings and user e-mail/IP are stripped before sending.

### Background jobs (Celery)
`backend/celery_app.py` and `backend/tasks.py`. Run `celery -A celery_app.celery worker` and
`celery -A celery_app.celery beat` from `backend/`; the compose files do this. The schedule (UTC):

| Job | When | What |
|---|---|---|
| `monthly-depreciation` | 1st of the month, 02:00 | depreciation for the month that ended |
| `daily-backup` | 01:30, or every `BACKUP_INTERVAL_HOURS` | consistent backup (dump, attachments, manifest) into `BACKUP_FOLDER`, prune by `BACKUP_RETENTION_DAYS` |
| `verify-backups` | 07:00 | alert `ORG_EMAIL` when the newest backup is older than `BACKUP_MAX_AGE_HOURS` or damaged |
| `weekly-restore-drill` | Sunday 03:00 | restore the newest backup into `RESTORE_DRILL_DATABASE_URL` and verify it (skipped if unset) |
| `auth-state-cleanup` | hourly | delete expired sessions, lockouts, reset tokens and blocklist rows |
| `grant-expiry-alerts` | 06:00 | e-mail `ORG_EMAIL` once per grant at 30 and 7 days before its end |

- **Idempotent.** A retried or duplicated run does no harm.
- **Audit logs are never deleted.**
- **Identity.** Jobs act as `SYSTEM_TASK_USERNAME` (default: the first active administrator).
- **Secrets.** The worker and beat need the same secrets as the API (`SECRET_KEY`, `JWT_SECRET_KEY`,
  `TWO_FACTOR_ENCRYPTION_KEY`).

### Fixed assets in the ledger (G21)
- **Accounts.** Each asset can name its cost, accumulated depreciation and depreciation expense accounts,
  plus a cost center and project. Without them the organization defaults are used:
  `depreciation_expense_account_code` 5500 and `accumulated_depreciation_account_code` 1220.
- **Monthly charge.**
  - Straight line, or double declining balance.
  - Never below the salvage value; the last month takes what is left.
  - At most once per asset and month, enforced by a unique constraint.
- **The run.** Fixed Assets → Monthly depreciation, or `POST /assets/depreciation/run {period: "YYYY-MM"}`.
  It shows a preview first. It creates one journal entry for the month, with source `depreciation`.
- **Posting.** With `auto_post_depreciation` off (the default) the entry is left **submitted** for
  approval. On, it is posted at once. Either way every posting check has passed, including the closed
  period check.
- **Discarding.** An unposted run can be discarded (`DELETE /assets/depreciation/entries/<id>`), which
  undoes its charges.

### Performance (G30)
- **Indexes.** Migration 0008 indexes every foreign key, plus `journal_entries(entry_date, is_posted)`,
  status, source and reference number, `journal_entry_lines(account_id, journal_entry_id)` and the audit
  trail.
- **Per-row queries removed** from these endpoints:
  - the journal list;
  - grant utilization (all grants in 3 queries);
  - the project summary;
  - the budget comparison;
  - the dashboard.
- **Wrong dashboard figures fixed.** The monthly revenue trend joined lines with every account and
  multiplied the amounts.
- **Measured.** `backend/scripts/benchmark_reports.py` seeds 100,000 ledger lines on PostgreSQL and times
  every report. Results are in [docs/performance.md](docs/performance.md): all reports are under 1 s
  (p95).

### Other changes
- **Audit column.** `audit_logs.action` is now 50 characters. Actions such as `PASSWORD_RESET_REQUESTED`
  did not fit in 20, which broke password resets on PostgreSQL.
- **Validation.** Request bodies of the new endpoints and of asset create/update are checked with schemas
  (`utils/schemas.py`): 400 with per-field errors.
- **Error handling.** Posting, dimension and duplicate-data errors are mapped to clear 4xx answers
  app-wide.

### Dependency audit
- **Python.** `pip-audit` on the pinned `requirements.txt` found known vulnerabilities in Flask,
  Werkzeug, PyJWT, cryptography, gunicorn (request smuggling), Pillow, bleach, marshmallow and
  python-dotenv. They are pinned to fixed versions now.
- **Pillow.** One Pillow advisory (CVE-2026-137940) has no fixed release yet. Pillow is only used to
  write QR codes and PDFs from data the server generates.
- **Frontend.** axios is raised to 1.23. Phase 10 moved routing to react-router 7.18.8, which fixes the
  remaining react-router advisories; `npm audit --omit=dev` reports no vulnerabilities.
- **Build tooling.** Since Phase 12 (Tailwind CSS 4) the full `npm audit`, build tools included, reports
  no vulnerabilities.
- **CI runs both** (the `audit` job, Phase 9); run them by hand before each release too: `pip-audit -r requirements.txt` and `npm audit --omit=dev`.

### Upgrading to Phase 5
1. `python database_setup.py upgrade` applies migrations 0007 and 0008.
   - On a large database, building the indexes locks the tables briefly: run it in a quiet window.
2. Add to the environment: `TWO_FACTOR_ENCRYPTION_KEY`, `METRICS_TOKEN`, optionally `SENTRY_DSN` and
   `ORG_EMAIL` (see `.env.production.example`).
3. Serve over HTTPS (see above). Everyone signs in again after the upgrade, because tokens moved to
   cookies.
4. Start the `celery` and `celery-beat` services.
5. Turn on "Require 2FA" for the privileged roles once their users are ready.

## 🏁 Enterprise readiness (Phase 6)

| Area | What there is | Where |
|---|---|---|
| Backup and restore (RPO/RTO) | `create_backup()`: a `pg_dump` and the row counts and ledger totals taken from one exported snapshot, plus an attachments archive and a SHA-256 manifest. `scripts/restore_backup.py` restores only into an empty database and verifies the revision, counts and totals. Daily backup check and weekly restore drill, both with e-mail alerts. `GET /api/v1/data-exchange/backups` | [operations-runbook.md](docs/operations-runbook.md), [restore-drills.md](docs/restore-drills.md) |
| Rollback | `scripts/deploy-production.sh deploy/rollback/status`. Each deploy records the release and takes a backup first; a failed deploy that did not change the schema rolls back automatically; `rollback --with-schema` also downgrades the schema. `database_setup.py status/backup/downgrade` | runbook, section 6 |
| Parallel run | Reconciles the legacy system's trial balance (CSV or Excel, with an optional account mapping) with this system's, account by account. On the Reports page and at `POST /api/v1/data-exchange/parallel-run/compare`; downloads an Excel file with a sign-off sheet | [parallel-run.md](docs/parallel-run.md) |
| Load | `scripts/load_test.py`: 50 concurrent users, all p95 under 1 s; the dashboard overview is cached for `DASHBOARD_CACHE_SECONDS` | [performance.md](docs/performance.md) |
| Training | `scripts/seed_training_data.py`: training users for every role and a small dataset (refuses production) | [training-plan.md](docs/training-plan.md) |
| Readiness | Re-scored scorecard and the sign-off for the Financial Manager and internal auditor | [readiness-scorecard.md](docs/readiness-scorecard.md) |

Two PostgreSQL client-version findings from the restore drill, now handled in code:
- `pg_restore` cannot read a dump made by a newer `pg_dump`. The manifest records the version, and the restore refuses early with a clear message.
- `pg_restore` 17 and later sends `SET transaction_timeout`, which PostgreSQL 15 and 16 reject. The restore streams the SQL through `psql` without that setting.

### Upgrading to Phase 6
1. New environment variables (see `.env.production.example`): `FRONTEND_URL`,
   `BACKUP_INTERVAL_HOURS`, `BACKUP_MAX_AGE_HOURS` and `RESTORE_DRILL_DATABASE_URL`. Create the
   drill database first.
2. `docker-compose.prod.yml` changes:
   - its last line read `driver: bridg`; it now reads `driver: bridge`;
   - the API now gets the `MAIL_*` settings, so password reset e-mails can be sent;
   - Prometheus listens on 127.0.0.1 only.
3. Set up the off-site copy of `./backups` (runbook, section 3.4). Without it, losing the server means losing the data.
4. No database migration.

## 🔒 Security hardening (Phase 7)

Closes the open findings of the security guide (section 12):

| Finding | Now |
|---|---|
| `user_admin` could grant Administrator or `'*'` | No one grants, or acts on accounts holding, permissions they do not hold; unknown permission names are refused |
| Temporary passwords were not forced to change | A password set by an administrator (reset, new account, generated `admin` password) must be changed at the next login |
| No reset-password page | "Forgot your password?" on the login page and the `/reset-password` page the e-mail links to |
| Reversals posted by one person | With segregation of duties on, a reversal is submitted and another user posts it |
| Lockout per IP only | Per account (5 failures from any IP, 15 minutes) and per IP (20, 30 minutes); administrators can unlock |
| Attachments ignored the data scope | They follow the scope of their document |
| Audit log editable in the database | Triggers reject `UPDATE`/`DELETE`/`TRUNCATE`; optional least-privilege application role (`grant-app-role`) |
| Raw error text in responses | A `request_id` only (also fixed: `validate_request` returned the view's own exception text as a 400) |
| Others | Content-Security-Policy from nginx (no inline script); the broken service worker retired (it cached `index.html` and old paths; `sw.js` now only removes itself); 2FA key rotation; session = refresh-token lifetime; minimal anonymous health check; one environment block for all backend containers |

### Upgrading to Phase 7
1. Migration `0009` (`python database_setup.py upgrade`, run by the deploy script): two `users` columns and the audit-log triggers.
2. `docker-compose.prod.yml` now has one `x-app-environment` block. Check the effective values with `docker compose -f docker-compose.prod.yml config` before deploying. `.env.production.example` gained `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DATABASE_URL`, `TWO_FACTOR_PREVIOUS_KEYS`, `LOGIN_MAX_FAILURES_PER_ACCOUNT`, `LOGIN_MAX_FAILURES_PER_IP` and `MAX_ATTACHMENT_BYTES`, and lost the variables the code never read.
3. Recommended: the least-privilege database role ([security guide](docs/security-guide.md) section 6.4).
4. Behaviour users will notice: reversals wait for a second person, new accounts change their password at first login, and a locked account shows "Account temporarily locked".
5. The frontend build must contain no inline script, or the Content-Security-Policy blocks it. Since Phase 11 the Vite build writes none, and `npm run check:csp` (run by the Dockerfile and CI) fails the build if one appears.

## 🧩 Remaining technical gaps (Phase 8)

| Gap | Now |
|---|---|
| Backups not encrypted, manifest not signed (security guide, gap 11) | With `BACKUP_ENCRYPTION_KEY` the dump and uploads archive are encrypted (AES-256-GCM, in chunks) and the manifest is signed (HMAC-SHA256); restores check the signature first and decrypt into a private temporary folder. Key rotation through `BACKUP_PREVIOUS_KEYS` |
| Signing in again in the same second as a revocation failed (gap 17) | Tokens carry a microsecond issue time (`iat_us`) |
| nginx `/health` always answered 200 (gap 14) | Passed to the backend: `503` when the database is down, `502` when the backend is |
| No frontend unit tests | Jest (Vitest since Phase 11) + React Testing Library (`npm run test:ci`, in CI): password rules, mandatory password change, forgot/reset password, auth context events, the API layer's CSRF, refresh and 403 handling |
| `api/reports.py` (1000 lines) | The package `api/reports/`: statement builders, core statements, programme reports, aging, budget; same URLs and endpoint names, pinned by a test |

Also: the deploy script's Redis check authenticates (it failed with `NOAUTH`), and its web and API checks use HTTPS (port 80 only redirects, which `curl -f` counted as success).

### Upgrading to Phase 8
1. Generate `BACKUP_ENCRYPTION_KEY` (see `.env.production.example`), store it in two places off the server, and set `BACKUP_REQUIRE_ENCRYPTION=true`. The deploy script refuses the `CHANGE_ME` placeholder. **A lost key means the encrypted backups cannot be restored** ([runbook](docs/operations-runbook.md) section 3.5).
2. Older, unsigned backups restore with `scripts/restore_backup.py --allow-unsigned` while a key is configured.
3. Tokens issued before the upgrade keep working until they expire. No migration.

## 🧹 Code health (Phase 9)

| Before | Now |
|---|---|
| Dead files: an old config, an unused endpoint module, a report scheduler that could not import, an unused security manager and helpers, old frontend screens, empty scripts and placeholder docs | Removed, along with commented-out code and about 37 files' unused imports. CI lints for undefined names and unused imports (`flake8 --select=F`) |
| A malformed date, amount or JSON body could answer 500 | `utils/query_params.parse_date` / `parse_decimal` raise `InputError`, answered as 400 with a clear message; a JSON body that is not an object is refused with 400. A test sends malformed input to every `/api/v1` route and allows no 500 |
| `pytest.ini` hid every `DeprecationWarning` and `UserWarning` | Warnings are shown; a deprecation raised from the project's own code fails the run. `datetime.utcnow()` is replaced by `utils/clock.utcnow()`, `Model.query.get()` by `db.session.get()` / `db.get_or_404()` |
| Coverage not measured | Measured in CI (`pytest --cov`, `.coveragerc`); the build fails under 70% |
| Dependency audits by hand | A CI `audit` job runs `pip-audit` and `npm audit --omit=dev` |
| `requirements.txt` mixed production, test and unused packages | Production pins only (the Docker image installs these); `requirements-dev.txt` adds pytest, pytest-cov, flake8, pip-audit. Unused packages removed. `react-scripts` moved to `devDependencies`; `recharts` upgraded (3.5 shipped `eslint` as a runtime dependency) |
| `api/users.py` and `api/suppliers.py` (about 1000 lines each) | Packages `api/users/` and `api/suppliers/`; same URLs, methods and endpoint names, pinned by a test |

Also: the users' activity filter now includes the whole end day, and the audit's user-activity summary no longer fails on SQLite.

### Upgrading to Phase 9
No migration and no new settings. Developers install `requirements-dev.txt` instead of `requirements.txt`.

## 🧭 Frontend platform (Phase 10)

| Before | Now |
|---|---|
| react-router-dom 6, with advisories fixed only in v7 | react-router 7.18.8 (still React 18 then, same component routes); `npm audit --omit=dev`: no vulnerabilities. The CI gate is raised from `critical` to `high` |
| Node 18 (out of support since April 2025) in CI and the frontend image | Node 22 LTS; `package.json` declares Node 20 or newer, which react-router 7 needs |
| CI actions on versions that run on the deprecated Node 20 | `actions/checkout`, `setup-python`, `setup-node` v7 |
| Route guards and the 15 page routes inline in `App.jsx`, untested | `src/routes.jsx` (`APP_ROUTES`: page, permission) and `components/Auth/RouteGuards.jsx`; tests for the guards (session check, login redirect, mandatory password change, 2FA setup, permissions) and a test that the menu offers exactly the pages each permission opens |

### Upgrading to Phase 10
No backend change. Rebuild the frontend image (`node:22-alpine`). Developers need Node 20 or newer.

## ⚡ Build tooling: Vite (Phase 11)

| Before | Now |
|---|---|
| Create React App (`react-scripts` 5), no longer maintained; about 1,100 build packages | Vite 8 (`vite.config.mjs`); 1,138 packages removed, 157 added. A production build takes about 5 seconds |
| Jest 27 through `react-scripts test`, with workarounds for axios and `TextEncoder` | Vitest 5 with jsdom; the same 70 tests, no workarounds |
| Lint only inside the build, only on bundled files | `npm run lint` (ESLint 10, rules of hooks), a CI step that fails on any warning. It covers every file: it found 11 modules nothing imported (removed) and 3 undefined names in them, plus unused variables, missing hook dependencies and a pointless `try/catch` (fixed) |
| `INLINE_RUNTIME_CHUNK=false` to keep inline script out of `index.html`, checked with a `grep` | Vite writes none; `npm run check:csp` checks for any inline script or event handler (comments ignored) in the Dockerfile and CI |
| Full `npm audit` (build tools included): 71 findings (4 critical, 39 high) | 2 moderate (Tailwind 3), none high or critical; CI now fails on any advisory in the runtime packages and on high/critical ones in the build tools |

Unchanged: `REACT_APP_API_URL` (Docker, CI, deployment), the output folder `build/`, the dev server port 3000, the routes, and what the browser receives apart from file names (`build/assets/` instead of `build/static/`; nginx caches by extension).

### Upgrading to Phase 11
No backend change. Rebuild the frontend image. Developers need Node 22.12 or newer, run `npm ci` again, and use `npm run lint`; `npm start`, `npm test` and `npm run build` keep their names.

## 🎨 Styles: Tailwind CSS 4 (Phase 12)

| Before | Now |
|---|---|
| Tailwind CSS 3 through PostCSS and autoprefixer, configured in `tailwind.config.js` and `postcss.config.js` | Tailwind CSS 4 through its Vite plugin (`@tailwindcss/vite`), configured in `src/index.css` (`@theme`, `@plugin`); the two config files, PostCSS and autoprefixer are removed |
| Full `npm audit`: 2 moderate findings (`postcss-selector-parser` through Tailwind 3 and `@tailwindcss/typography`) | No vulnerabilities. `@tailwindcss/typography` is removed: no page used its `prose` classes. CI now fails on a moderate advisory in the build tools too |
| | Class names renamed where Tailwind 4 changed them (`shadow-sm` → `shadow-xs`, `shadow` → `shadow-sm`, `rounded` → `rounded-sm`, `outline-none` → `outline-hidden`, `flex-shrink-0` → `shrink-0`, `bg-opacity-50` → `bg-black/50`...) |

The pages look as before. The Tailwind 3 colors are kept (Tailwind 4's default palette is more saturated, red most of all), and so are Tailwind 3's default border color, placeholder color and pointer cursor on buttons. Screenshots of the login and password-reset pages and of a sample of 98 classes, light and dark, match the Tailwind 3 build apart from text antialiasing.

**Supported browsers.** Tailwind 4 needs Safari 16.4, Chrome 111 or Firefox 128, or newer (all released in 2023 or 2024). Older browsers show the pages without part of their styling.

### Upgrading to Phase 12
No backend change. Rebuild the frontend image. Developers run `npm ci` again. Check that the organization's browsers meet the versions above.

## ⚛️ React 19 (Phase 13)

| Before | Now |
|---|---|
| React 18.3 | React 19.3; the code used none of the APIs React 19 removed (`ReactDOM.render`, `defaultProps` on function components, `propTypes`, string refs, legacy context, `react-dom/test-utils`) |
| `@testing-library/react` 14 (React 18 only) | 16, with `@testing-library/dom` 10 declared; the same 70 tests pass, with no warnings |
| One main JavaScript file (would reach 525 kB with React 19, over Vite's 500 kB warning) | React in its own file (`build/assets/react-*.js`, 218 kB): it changes only on a React upgrade, so browsers keep it cached across releases; the app's main file is 306 kB. Both load in parallel (`modulepreload`) |
| Search fields: the magnifier icon covered the start of the text (the `form-input` padding overrode `pl-10`; already the case with Tailwind 3) | Fixed in the 10 search fields (`pl-10!`) |
| `manifest.json` and `index.html` pointed to icons and screenshots that did not exist, a browser warning on every page | References removed; `favicon.ico` stays the app icon |

Checked by logging in through the login form on a seeded training database and opening all 15 pages with the React 18 and the React 19 build: the same text and the same screenshots (apart from clock times and new audit entries), and no exception or console error on any page.

Minor updates: react-hook-form 7.94, react-hot-toast 2.6.1, date-fns 4.4, `@tailwindcss/forms` 0.5.11. `@tanstack/react-query` stays on 4 (it supports React 19; version 5 changes its API and is a separate step).

### Upgrading to Phase 13
No backend change. Rebuild the frontend image. Developers run `npm ci` again.

## 🧪 Tests

```bash
cd backend
python -m pytest                                    # with coverage: python -m pytest --cov

cd frontend
npm run test:ci
```

CI (`.github/workflows/ci.yml`) runs a lint, the backend tests with a 70% coverage floor, a dependency audit, the migrations and a real backup/restore on
PostgreSQL 15 (`MIGRATION_TEST_DATABASE_URL`, `RESTORE_TEST_DATABASE_URL`), the frontend unit tests and a
frontend production build on pushes to `main` and on pull requests. The backend tests also
check that every request in `frontend/src/services/api.js` matches a backend route.

## 📚 Documentation

- [User Manual](docs/user-manual.md)
- [Deployment Guide](docs/deployment-guide.md)
- [Developer Guide](docs/developer-guide.md)
- [Security Guide](docs/security-guide.md)
- [Operations Runbook](docs/operations-runbook.md) (backup, restore, rollback, jobs, monitoring)
- [Restore drill log](docs/restore-drills.md)
- [Training Plan](docs/training-plan.md)
- [Parallel run](docs/parallel-run.md)
- [Readiness scorecard](docs/readiness-scorecard.md)
- [Report performance](docs/performance.md)

## 🤝 Contributing

Please read our [contributing guidelines](CONTRIBUTING.md) before submitting pull requests.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.