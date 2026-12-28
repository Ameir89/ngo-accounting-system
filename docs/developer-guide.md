# Developer guide

This guide is for developers joining the project. It explains how the code is organised, how a request
flows through the backend, how the accounting core works, and how to change the schema, add an endpoint
and run the tests.

Functional behaviour (journal workflow, periods, grants, procurement, governance, 2FA, monitoring) is
described in the [README](../README.md); this guide links to it instead of repeating it. Related documents:
[security guide](security-guide.md), [deployment guide](deployment-guide.md),
[operations runbook](operations-runbook.md) and [report performance](performance.md).

---

## 1. Repository layout

| Path | What it holds |
|---|---|
| `backend/app.py` | Application factory `create_app()` and the module-level `app` used by gunicorn (`app:app`) |
| `backend/config.py` | `Config`, `DevelopmentConfig`, `ProductionConfig`, `TestingConfig`; every setting is read from the environment |
| `backend/models.py` | All SQLAlchemy models (one file), plus `_index_foreign_keys()` which indexes every foreign key |
| `backend/api/` | One Flask blueprint per area (`auth.py`, `journals.py`, `treasury.py`, ...); `reports/`, `users/` and `suppliers/` are packages (see 2.1) |
| `backend/services/` | Business logic used by the blueprints and the jobs (posting, actuals, budget control, depreciation, backups, ...) |
| `backend/utils/` | Cross-cutting helpers: permission decorator, permissions catalogue, request schemas, error handlers, observability, CORS, rate limiter |
| `backend/migrations/` | Alembic (Flask-Migrate) environment and the revisions `0001` ... `0008` |
| `backend/database_setup.py` | Command-line tool for creating, migrating, checking and backing up the database |
| `backend/celery_app.py`, `backend/tasks.py` | Celery application, beat schedule and the scheduled jobs |
| `backend/gunicorn.conf.py` | Production process settings (bind, workers, Prometheus multiprocess hooks) |
| `backend/scripts/` | `benchmark_reports.py`, `restore_backup.py`, `restore_drill.py`, `seed_training_data.py` |
| `backend/tests/` | pytest suite (`conftest.py` holds the shared fixtures) |
| `frontend/` | React 19 app built with Vite (`vite.config.mjs`; entry `index.html` and `src/index.jsx`, output `build/`), tested with Vitest, linted with ESLint (`eslint.config.mjs`), routing with react-router 7, Node 22.12 or newer; all HTTP calls are in `frontend/src/services/api.js` |
| `frontend/src/routes.jsx` | The signed-in pages and the permission each needs (`APP_ROUTES`); guards in `src/components/Auth/RouteGuards.jsx` |
| `docker/` | `Dockerfile.backend`, `Dockerfile.frontend`, `nginx.conf` (production TLS + `/api` proxy) |
| `docker-compose.yml` / `docker-compose.prod.yml` | Development stack / production stack |
| `.github/workflows/ci.yml` | CI pipeline |
| `requirements.txt` (repository root) | Pinned production Python dependencies (the Docker image installs only these) |
| `requirements-dev.txt` (repository root) | `-r requirements.txt` plus the test and lint tools (pytest, pytest-cov, flake8, pip-audit) |
| `backend/.coveragerc`, `backend/pytest.ini` | Coverage settings (CI fails under 70%) and the pytest warning policy (see 8.1) |

---

## 2. Architecture

### 2.1 Application factory (`backend/app.py`)

`create_app(config_name=None, config_overrides=None)` builds the app in this order:

1. Loads the config class named by `config_name` or `FLASK_ENV` (default `development`), applies
   `config_overrides` (used by tests), then calls the class's `init_app()`. `ProductionConfig.init_app()`
   refuses to start with weak secrets (see the security guide).
2. Wraps the WSGI app in `ProxyFix` when `TRUSTED_PROXY_COUNT > 0`.
3. Registers Flask-Talisman: CSP `default-src 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`,
   `Referrer-Policy: no-referrer`; HTTPS redirect and HSTS only when `FORCE_HTTPS=true`.
4. Initialises SQLAlchemy and Flask-Migrate (`compare_type=True`, `render_as_batch=True`). The schema is
   never created with `db.create_all()` in the application.
5. `setup_cors(app)` (`utils/cors_config.py`), then `JWTManager` with the `token_in_blocklist_loader`
   (`services/token_service.is_token_revoked`) and JWT error callbacks.
6. `limiter.init_app(app)` (`utils/rate_limit.py`); limits are declared per route.
7. `setup_logging()` and `init_observability()` (`utils/observability.py`).
8. Registers the 24 blueprints under `/api/v1/...` (see the table below), `/health`, `/api/v1/health` and
   `/api/docs`.
9. `setup_error_handlers(app)` (`utils/error_handlers.py`).

| URL prefix | Blueprint file |
|---|---|
| `/api/v1/auth` | `api/auth.py` |
| `/api/v1/accounts` | `api/accounts.py` |
| `/api/v1/journal-entries` | `api/journals.py` |
| `/api/v1/reports` | `api/reports/` (package: `blueprint.py`, `financial_data.py` builders, `statements.py`, `programme.py`, `aging.py`, `budget.py`) |
| `/api/v1/grants` | `api/grants.py` and `api/grant_management.py` |
| `/api/v1/projects` | `api/projects.py` and `api/project_management.py` |
| `/api/v1/suppliers` | `api/suppliers/` (package: `blueprint.py`, `directory.py`, `purchase_orders.py`, `invoices.py`, `payments.py`, `analytics.py`) |
| `/api/v1/assets` | `api/assets.py` |
| `/api/v1/cost-centers` | `api/cost_centers.py` |
| `/api/v1/donors` | `api/donors.py` |
| `/api/v1/budgets` | `api/budgets.py` |
| `/api/v1/currencies` | `api/currencies.py` |
| `/api/v1/dashboard` | `api/dashboard.py` |
| `/api/v1/data-exchange` | `api/data_exchange.py` |
| `/api/v1/users` | `api/users/` (package: `blueprint.py`, `guards.py` privilege checks, `accounts.py`, `passwords.py`, `activity.py`, `roles.py`, `analytics.py`) |
| `/api/v1/organization` | `api/organization.py` |
| `/api/v1/audit` | `api/audit.py` |
| `/api/v1/fiscal-years` | `api/periods.py` |
| `/api/v1/treasury` | `api/treasury.py` |
| `/api/v1/attachments` | `api/attachments.py` |
| `/api/v1/procurement` | `api/procurement.py` |
| `/api/v1/governance` | `api/governance.py` |

Two blueprints share the `/grants` and `/projects` prefixes; route paths must not collide.

### 2.2 Layers

- **Blueprints (`api/`)** parse the request, apply permission and scope checks, call services, write the
  audit record and commit. Keep business rules out of them where a service already owns the rule.
- **Services (`services/`)** hold the rules and are reused by the API, the Celery jobs and the scripts.
  Most service functions do not commit; the caller commits once so a change and its audit record land in
  the same transaction.
- **Models (`models.py`)** are plain SQLAlchemy 2 declarative models on the shared `db` object.
- **Utilities (`utils/`)**:

| Module | Purpose |
|---|---|
| `decorators.py` | `@check_permission(name)`: JWT, active user, 2FA requirement, permission check, sets `g.current_user` |
| `permissions.py` | `PERMISSION_GROUPS`, `ALL_PERMISSIONS`, `READ_PERMISSIONS`, `DEFAULT_ROLES` (single source of truth) |
| `schemas.py` | marshmallow schemas and `@use_schema(SchemaClass)`; result in `request.validated_data` |
| `request_validator.py` | Older `RequestValidator` (`validate_request('login')`, `validate_query_params(...)`) still used by several blueprints |
| `error_handlers.py` | JSON error responses and domain-exception mapping; `internal_error_reference(e)` |
| `observability.py` | Request IDs, JSON request log, `/metrics`, Sentry; `record_task()` for jobs |
| `cors_config.py` | CORS from `CORS_ORIGINS` (explicit origins, credentials allowed) |
| `rate_limit.py` | Shared Flask-Limiter instance (`limiter`) |
| `validators.py` | `validate_email`, `validate_password` and other field validators |
| `numbering.py` | `save_with_unique_number()` / `next_number()` for document numbers such as `JE202612` + 4 digits |
| `query_params.py` | `parse_bool()`, `parse_date(value, field)` and `parse_decimal(value, field)`; malformed input raises `InputError`, answered as 400 |
| `clock.py` | `utcnow()` (naive UTC, replaces the deprecated `datetime.utcnow()`) and `utc_from_timestamp()` |
| `account_rules.py` | Account helpers |

Rate limits are declared per route with `@limiter.limit(...)` from `utils/rate_limit.py`.
Read request values with the `query_params` parsers, not `datetime.strptime` or `Decimal(...)` directly:
a bad value then gets a 400 with a clear message instead of a 500. A JSON body that is not an object is
refused with 400 before any route runs (`utils/error_handlers.py`).

### 2.3 Error handling (`utils/error_handlers.py`)

| Exception | Response |
|---|---|
| `services.posting_service.PostingError` | `{"message": ...}` with `error.status` (400 by default; 403, 404, 409 are used), session rolled back |
| `services.dimensions.DimensionError`, `services.two_factor_service.TwoFactorError` | 400 |
| `marshmallow.ValidationError` (raised by `@use_schema`) | 400 `{"message": "Validation failed", "errors": {field: [...]}}` |
| `sqlalchemy.exc.IntegrityError` | 409, session rolled back; only the exception class is logged |
| any other exception | 500 `{"error", "message", "status_code", "request_id"}`; traceback logged under the request ID; `detail` is added only in debug |

When an endpoint catches an exception itself, return `internal_error_reference(e)` as `request_id` instead
of `str(e)` (raw text can contain SQL, paths or data).

### 2.4 Observability (`utils/observability.py`)

- Every request gets `g.request_id` (the incoming `X-Request-ID` if it matches `^[A-Za-z0-9._-]{8,64}$`,
  otherwise a new UUID); it is returned in `X-Request-ID` and added to every log record.
- One log line per `/api/` request (method, route template, status, duration, user id) on the
  `ngo.requests` logger; JSON when `LOG_FORMAT=json`. Bodies, headers, tokens and query strings are never
  logged.
- `/metrics` (Prometheus) requires `Authorization: Bearer <METRICS_TOKEN>`; it answers 404 when no token
  is configured. Metrics: `ngo_http_requests_total`, `ngo_http_request_duration_seconds`,
  `ngo_http_exceptions_total`, `ngo_http_requests_in_progress`, `ngo_background_tasks_total`.
- Sentry starts only when `SENTRY_DSN` is set (never in tests), with `send_default_pii=False` and a
  `before_send` that strips cookies, request bodies, query strings and secret-looking headers.

---

## 3. Request lifecycle

```
browser / API client
  -> nginx (production: TLS, /api proxy, rate limits)            docker/nginx.conf
  -> gunicorn worker                                              backend/gunicorn.conf.py
  -> ProxyFix (client IP / scheme, TRUSTED_PROXY_COUNT)           app.py
  -> Talisman (HTTPS redirect when FORCE_HTTPS, security headers)
  -> CORS (explicit origins)                                      utils/cors_config.py
  -> observability before_request (request id, metrics)           utils/observability.py
  -> Flask-Limiter per-route limits (login, 2FA, password)        utils/rate_limit.py
  -> @check_permission('...')                                     utils/decorators.py
       -> @jwt_required(): token from Authorization header or cookie; CSRF check for cookies
       -> token_in_blocklist_loader -> token_service.is_token_revoked
       -> user exists and is_active; role requires 2FA?; permission or '*'
       -> g.current_user = user
  -> @use_schema(Schema) (optional)                               utils/schemas.py
  -> view: scope checks, services, log_audit_trail(commit=False), db.session.commit()
  -> error handlers / after_request (X-Request-ID, request log, metrics)
```

### 3.1 Authentication (`config.py`, `api/auth.py`)

- `JWT_TOKEN_LOCATION = ['headers', 'cookies']`. A `Authorization: Bearer` header is checked first
  (scripts, tests); browsers use httpOnly cookies.
- Cookie settings: `JWT_COOKIE_SECURE` (default `true`; `false` in `DevelopmentConfig` unless set),
  `JWT_COOKIE_SAMESITE` (default `Lax`), `JWT_COOKIE_CSRF_PROTECT = True`, `JWT_CSRF_IN_COOKIES = True`,
  access cookie path `/api/`, refresh cookie path `/api/v1/auth/`, CSRF cookies on `/`.
- For cookie-authenticated POST/PUT/PATCH/DELETE the client must copy the `csrf_access_token` cookie (or
  `csrf_refresh_token` for `/auth/refresh`) into the `X-CSRF-TOKEN` header. `frontend/src/services/api.js`
  does this.
- Lifetimes: `JWT_ACCESS_MINUTES` (30) and `JWT_REFRESH_DAYS` (7).
- `AUTH_TOKENS_IN_BODY=true` adds `access_token` / `refresh_token` to the login and refresh JSON.
  `TestingConfig` turns it on, which is why the test fixture `login` can return a Bearer header.
- Each login creates a `UserSession` row (`services/session_service.py`, at most 3 open sessions per
  user); the JWT carries its `session_id`. `is_token_revoked()` rejects a token when its `jti` is in
  `token_blocklist`, when its session is revoked, or when it was issued before the user's
  `user_token_revocations.revoked_before` (password change, deactivation, logout-all, 2FA reset).

### 3.2 Authorization (`utils/decorators.py`, `utils/permissions.py`)

`@check_permission('journal_post')` must be the first decorator under `@bp.route(...)`. It:

1. runs `@jwt_required()`;
2. loads the user (`401` if missing or inactive);
3. returns `403 {"code": "password_change_required"}` while `users.must_change_password` is set (a
   password set by an administrator, Phase 7), then `403 {"code": "two_factor_setup_required"}` when the
   user's role has `require_two_factor` and the user has not enabled 2FA;
4. returns `403` unless the permission or `'*'` is in the role's JSON permission list;
5. sets `g.current_user`.

The endpoints under `/auth/2fa`, `/auth/me`, `/auth/sessions`, `/auth/logout-all` and
`/auth/change-password` use `@jwt_required()` only, so a user who must set up 2FA or change a temporary
password can still reach them.

Endpoints that let one user change another's account or role call `_beyond_actor` / `_target_guard`
(`api/users/guards.py`, built on `utils/permissions.missing_for`): nobody may hand out, or act on accounts holding,
permissions they do not hold. Use them in any new user or role endpoint.

Every permission used in `check_permission('...')` must be declared in `PERMISSION_GROUPS`;
`tests/test_permissions.py` scans `api/*.py` with the regex `check_permission\('([a-z_]+)'\)`, so write the
name in single quotes or the test will not see it.

### 3.3 Data scope (`services/scope_service.py`)

Users have `data_scope` `'all'` (default) or `'unit'` with an `org_unit_id`. For a unit-scoped user:

| Helper | Use |
|---|---|
| `visible_project_ids()` | `None` (= everything) or the set of project ids in the user's unit subtree |
| `filter_projects(query)`, `filter_by_project_column(query, column)`, `filter_journal_entries(query)` | Restrict list queries |
| `require_project_visible(p)`, `require_grant_visible(g)`, `require_budget_visible(b)`, `require_unit_visible(unit_id, project_id)` | `abort(404)` for a single record outside the scope |
| `entry_visible(entry)` | Journal entry has a line on a visible project or was prepared by the user |
| `@scope_service.organization_wide` | Under `@check_permission`, returns 403 for organization-wide reports |

Records outside the scope answer **404** (they are not revealed), and list endpoints leave them out.
See the README section "Governance" for the business rules.

---

## 4. The accounting core

The rules are described in the README section "Accounting controls". This is where they live in code.

### 4.1 Posting (`services/posting_service.py`)

Every entry reaches the books through `post_entry(entry, user, system=False, allow_closed_period=False)`.
It calls `validate_for_posting()`:

- at least two lines; debits equal credits in the transaction currency **and** in base currency
  (`base_debit` / `base_credit`); a non-zero total;
- every account exists, is active and `is_postable` (header accounts refuse postings);
- `check_period_open(entry_date)`: no fiscal year at all means every date is open; otherwise the date must
  be in a period that is `open` (or `closed` with `allow_closed_period=True`, used by year-end close);
  `locked` periods never take postings;
- `grant_service.check_entry(entry)`: donor eligibility rules, closed grants and closed projects; warnings
  are returned in `entry.posting_warnings`.

For manual entries (`system=False`) it also enforces the workflow: status must be `submitted` or
`approved`, the poster cannot be the preparer while segregation of duties is on
(`check_reviewer()` -> `PostingError(..., 403)`), and entries whose base total reaches
`journal_approval_threshold` must be `approved`.

`create_system_entry(entry_date, description, lines, user, source, ...)` builds and posts (or, with
`post=False`, validates and leaves `submitted`) entries generated by the system: reversals, closing,
revaluation, depreciation, document postings. It computes base amounts with `apply_base_amounts()`,
numbers the entry with `save_with_unique_number()` and writes the `INSERT` and `POST` audit rows.

Other helpers: `money()` (Decimal quantised to cents, `ROUND_HALF_UP`), `organization_settings()` (cached
per request on `g`), `base_currency()`, `rate_for(currency, date)`.

### 4.2 Maker-checker workflow (`api/journals.py`)

| Endpoint | Permission | Rule |
|---|---|---|
| `POST /journal-entries` | `journal_create` | creates a `draft`, `source='manual'` |
| `PUT /journal-entries/<id>` | `journal_update` | drafts only (`_require_draft`) |
| `POST /<id>/submit` | `journal_create` | `draft` -> `submitted` |
| `POST /<id>/approve` | `journal_approve` | `submitted` -> `approved`; not by the preparer; approval matrix (`approval_service.authorize`) |
| `POST /<id>/reject` | `journal_approve` | `submitted`/`approved` -> `draft`, reason required |
| `POST /<id>/post` | `journal_post` | required attachment check, `budget_control.check_spending`, `post_entry` |
| `POST /<id>/reverse` | `journal_post` | new entry with swapped lines (`create_system_entry(source='reversal')`), reason required. With segregation of duties on it is created *submitted* (`post=False`, `pending_review: true`) and another user posts it; a rejected reversal can be resubmitted or deleted, not edited |
| `POST /<id>/unpost` | `journal_post` | always `410`: use reverse |
| `DELETE /<id>` | `journal_delete` | drafts only |

All single-entry routes go through `_visible_entry()` (data scope). The list eager-loads lines,
accounts, cost centers, projects, currency and users (`selectinload`) to keep the query count constant.

### 4.3 Actuals (`services/actuals_service.py`)

The single definition of actual expenditure: `SUM(base_debit - base_credit)` over lines of **posted**
entries, closing entries excluded, on **expense** accounts, within the dates. Use `actual_expenses()`,
`actual_expenses_by()`, `actual_expenses_map()`, `monthly_actuals()`, `grant_actual()` /
`grant_actuals()`, `budget_actual()` and `project_actual()`; do not write another SUM in a report.
`tests/test_actuals.py` covers the definition, and `tests/test_performance.py` checks that
`grant_actuals()` and `grant_actual()` agree.

### 4.4 Budget control (`services/budget_control.py`)

`available = budgeted - actual - committed`, where committed comes from approved / ordered / received
purchase-order lines tagged with the budget line, less what is already invoiced.
`check_spending(items)` is called when a spending document is approved or posted; the organization setting
`budget_control_mode` decides `off`, `warn` (returns warnings) or `block` (`PostingError` 409). Lines
without `budget_line_id` are not checked.

### 4.5 Depreciation (`services/depreciation_service.py`)

`preview(period_end)` and `run(period_end, user, post=None)` create one entry per month (source
`depreciation`) with straight-line or declining-balance charges capped at salvage value. A unique
constraint on `depreciation_entries(asset_id, entry_date)` makes the run idempotent.
`auto_post_depreciation` decides whether the entry is posted or left `submitted`. `release_entry(entry)`
undoes the charges when the unposted entry is discarded. The Celery job `tasks.monthly_depreciation`
calls `run()` as the system user.

### 4.6 Other services worth knowing

`period_service.py` (fiscal years, period status, year-end close), `fx_service.py` (revaluation),
`ap_service.py` (supplier invoices and payments in the ledger), `grant_service.py`, `project_service.py`,
`procurement_service.py`, `approval_service.py` (approval matrix and delegation), `attachment_service.py`,
`audit_service.py`, `two_factor_service.py`, `session_service.py`, `token_service.py`,
`backup_service.py`, `restore_service.py`, `restore_drill.py`, `parallel_run_service.py`.

---

## 5. Database migrations

### 5.1 Layout

Alembic (via Flask-Migrate) under `backend/migrations/`. Revision ids are set by hand and sequential:

| Revision | Content |
|---|---|
| `0001_baseline_schema` | Schema that `db.create_all()` produced before migrations existed |
| `0002_budget_approval_workflow` | Budget draft / submitted / approved |
| `0003_accounting_controls` | Journal workflow, base amounts, periods, account classification |
| `0004_documents_treasury` | Treasury, vouchers, advances, attachments |
| `0005_grants_and_projects` | Tranches, donor budgets, eligibility rules, MEL |
| `0006_procurement_and_governance` | Procurement cycle, org units, approval matrix, delegation |
| `0007_two_factor_authentication` | 2FA columns on users and roles |
| `0008_asset_ledger_links_and_indexes` | Asset ledger accounts, `audit_logs.action` to 50 chars, foreign-key and query indexes |

Both `app.py` and `database_setup.py` configure `Migrate(..., compare_type=True, render_as_batch=True)`;
batch mode is needed so `ALTER` operations work on SQLite (used by the test suite and possible in
development).

### 5.2 `database_setup.py` commands

Run from `backend/` with `DATABASE_URL` set (the URL is printed with the password hidden).

| Command | Effect | Exit code |
|---|---|---|
| `python database_setup.py create` | Migrate to head, then seed currencies, default roles, the `admin` user, chart of accounts and organization settings (idempotent) | 0 |
| `python database_setup.py upgrade` | `migrate_database()` then print drift | 1 if the schema differs from the models |
| `python database_setup.py status` | JSON: `current`, `head`, `pending`, `unknown_revision`, `drift` | 1 unless at head without drift |
| `python database_setup.py check` | Compare database and models | 1 on drift |
| `python database_setup.py backup` | `backup_service.create_backup()` (dump + attachments + manifest), prints the manifest summary | 2 on failure |
| `python database_setup.py downgrade <rev> --confirm` | Alembic downgrade (drops later columns/tables with their data; take a backup first) | 2 without `--confirm` |
| `python database_setup.py sync-roles` | Upgrade, then rewrite the permissions of the default roles (custom roles untouched) | 0 |
| `python database_setup.py cleanup` | Delete expired sessions, lockouts, reset tokens and blocklist rows | 0 |
| `python database_setup.py reset` | Drop every table and recreate; refused when `FLASK_ENV=production` unless `--yes-delete-all-data` | 2 when refused |

`create` takes the admin password from `ADMIN_PASSWORD` (at least 12 characters and `validate_password()`)
or generates one and prints it once.

### 5.3 Adoption of pre-migration databases

`migrate_database()` handles a database that has tables but no `alembic_version` (built by
`db.create_all()` before Phase 2):

- `BASELINE_TABLES` lists the tables revision `0001` creates. Missing baseline tables are created from the
  current models, then the database is stamped `0001` and upgraded.
- `ALTERED_AFTER_BASELINE` lists baseline tables that later revisions alter. If one of those is missing,
  adoption stops with an error, because creating it from the current models would make the later
  revision add its columns twice.

When a new revision alters a baseline table that is not yet in `ALTERED_AFTER_BASELINE`, add it there.
`tests/test_migrations.py::test_adopts_database_created_with_create_all` covers adoption.

### 5.4 Writing a migration

1. Change `models.py`. Give constraints explicit names (for example `name='fk_user_org_unit'`,
   `uq_depreciation_asset_date`) so batch mode and downgrades work on every database.
2. Bring a scratch database to head: `python database_setup.py upgrade`.
3. Generate the revision with the next sequential id:

   ```bash
   cd backend
   flask --app app.py db revision --autogenerate --rev-id 0009 -m "short description"
   ```

4. Review the generated file in `migrations/versions/`:
   - keep operations on existing tables inside `op.batch_alter_table(...)`;
   - for PostgreSQL enums, create and drop the type explicitly;
   - add data backfills (defaults for existing rows, new accounts if their code is free) as the earlier
     revisions do; never change existing posted financial data;
   - write a working `downgrade()`.
5. If an index may already exist on adopted databases, use the conditional helpers from `0008`:

   ```python
   def _index_names(table):
       return {ix['name'] for ix in sa.inspect(op.get_bind()).get_indexes(table)}

   def _create_index(table, name, columns):
       if name not in _index_names(table):
           op.create_index(name, table, columns, unique=False)

   def _drop_index(table, name):
       if name in _index_names(table):
           op.drop_index(name, table_name=table)
   ```

   Foreign-key columns get an index automatically from `models._index_foreign_keys()`
   (`ix_<table>_<column>`); autogenerate will add it to the revision.
6. If the revision introduces permissions, add them to `utils/permissions.py` and tell operators to run
   `python database_setup.py sync-roles`.
7. Run `python -m pytest tests/test_migrations.py` (SQLite), and against PostgreSQL with
   `MIGRATION_TEST_DATABASE_URL` (section 8.3). The tests fail if the models and the migrations disagree
   (`schema_drift() == []` after upgrade, after downgrade + upgrade, and after adoption).

---

## 6. Background jobs (`celery_app.py`, `tasks.py`)

- `make_celery()` builds the Flask app (`FLASK_ENV`, default `production` here) and a Celery app whose
  tasks run inside `flask_app.app_context()`. Broker: `CELERY_BROKER_URL`, else `REDIS_URL`. Without a
  broker, or with `CELERY_TASK_ALWAYS_EAGER=true` (tests), tasks run inline.
- Settings: UTC, `task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`,
  1 hour hard time limit. Because a task can be redelivered, **every task must be idempotent**.
- Each job is a plain function `run_*` wrapped by a `@shared_task(name='tasks.<name>')`, so it can be run
  by hand (`flask --app app shell`, then `import tasks; tasks.run_cleanup_auth_state()`).
- Jobs act as `system_user()`: `SYSTEM_TASK_USERNAME`, else the first active user whose role has `'*'`.
- Outcomes are counted in `ngo_background_tasks_total{task, outcome}`.

| Beat entry | Task | Schedule (UTC) |
|---|---|---|
| `monthly-depreciation` | `tasks.monthly_depreciation` | 1st of the month, 02:00 |
| `daily-backup` | `tasks.daily_backup` | 01:30, or every `BACKUP_INTERVAL_HOURS` (1, 2, 3, 4, 6, 8, 12, 24) at minute 30 |
| `verify-backups` | `tasks.verify_backups` | 07:00 |
| `weekly-restore-drill` | `tasks.restore_drill` | Sunday 03:00 (skipped without `RESTORE_DRILL_DATABASE_URL`) |
| `auth-state-cleanup` | `tasks.cleanup_auth_state` | hourly at minute 15 |
| `grant-expiry-alerts` | `tasks.grant_expiry_alerts` | 06:00 |

No job deletes audit logs. Run the worker and beat from `backend/`:

```bash
celery -A celery_app.celery worker --loglevel=info
celery -A celery_app.celery beat --loglevel=info
```

To add a job: write `run_<name>()` in `tasks.py` (idempotent, uses services, commits its own work), wrap it
with `@shared_task(name='tasks.<name>')` calling `_tracked('<name>', run_<name>)`, add a beat entry to
`BEAT_SCHEDULE` if it is scheduled, and test it with the eager configuration (see
`tests/test_depreciation_tasks.py`).

---

## 7. Local setup

### 7.1 Backend

```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt # from the repository root: production pins + test/lint tools
cd backend
```

Configuration is read from environment variables, and from a `.env` file in the working directory
(`load_dotenv()` in `config.py`). Minimum for development:

| Variable | Example | Notes |
|---|---|---|
| `DATABASE_URL` | `postgresql://accounting_user:development_password@localhost:5432/accounting_db` | Required. `docker compose up -d postgres redis` starts the databases from `docker-compose.yml`. SQLite (`sqlite:///dev.db`) also works, but backups need PostgreSQL |
| `FLASK_ENV` | `development` | Default when unset. `DevelopmentConfig` generates throwaway `SECRET_KEY` / `JWT_SECRET_KEY` (tokens die on restart) and sets `JWT_COOKIE_SECURE=false` |
| `SECRET_KEY`, `JWT_SECRET_KEY` | 64 random characters | Optional in development, mandatory in production |
| `CORS_ORIGINS` | (empty) | In debug, `http://localhost:3000` / `3001` and `127.0.0.1` are allowed automatically |
| `ADMIN_PASSWORD` | 12+ characters | Optional; otherwise `create` prints a generated password |

```bash
python database_setup.py create
python app.py                        # dev server on 127.0.0.1:5000 (FLASK_RUN_HOST to change)
# or, like production:
gunicorn -c gunicorn.conf.py app:app # GUNICORN_BIND (0.0.0.0:5000), GUNICORN_WORKERS (4), GUNICORN_TIMEOUT (120)
```

With several gunicorn workers set `PROMETHEUS_MULTIPROC_DIR` to an empty writable directory (the Docker
image uses `/tmp/prometheus`) and a shared `RATELIMIT_STORAGE_URI` / `REDIS_URL`, otherwise each worker
counts on its own.

### 7.2 Frontend

```bash
cd frontend
npm ci
echo "REACT_APP_API_URL=http://localhost:5000/api/v1" > .env.local   # optional: this is the development default
npm start                                                              # Vite dev server, http://localhost:3000
npm run lint                                                           # ESLint, as CI runs it (no warning allowed)
npm run build && npm run check:csp                                     # build/ and the inline-script check
npm run preview                                                        # serve build/ locally
```

Change `package-lock.json` with the npm that CI uses (npm 10, bundled with Node 22), for example
`npx npm@10 install <package>`: npm 11 writes optional peer dependencies differently, and `npm ci` in
CI then refuses the lock file as out of sync.

**Styles (Tailwind CSS 4, Phase 12).** There is no `tailwind.config.js` or `postcss.config.js`: Tailwind
runs as a Vite plugin and is configured at the top of `src/index.css` (`@import 'tailwindcss'`, `@plugin`,
`@custom-variant dark`, and `@theme` for breakpoints, fonts, colors and animations). The `@theme` block pins
the Tailwind 3 colors for the families the app uses (gray, red, indigo, green, yellow, blue, purple,
orange, teal, pink, amber); add a family there before using a new one, or it renders with Tailwind 4's more
saturated default. Write custom CSS inside the `@layer utilities { ... }` block at the end of the file:
unlayered CSS outranks every Tailwind class in Tailwind 4, so a global rule outside the layer (such as the
`:focus-visible` outline) would override classes like `focus:outline-hidden`. `@apply` accepts Tailwind
classes only; to reuse a custom class, declare it with `@utility`.

**Custom classes and utilities.** The custom classes in `src/index.css` (`form-input`, `card-body`,
`btn-*`...) come after Tailwind's utilities, so where both set the same property the custom class wins:
`form-input pl-10` keeps the `form-input` padding. Mark the utility important (`pl-10!`) when it must win,
as the search fields with an icon do.

**Build chunks.** `vite.config.mjs` puts React (`react`, `react-dom`, `scheduler`) in its own file
(`build.rolldownOptions.output.codeSplitting.groups`), so it stays cached across releases. Pages are
already split by route (`React.lazy` in `src/routes.jsx`).

`REACT_APP_API_URL` is read at build time; the production build defaults to the relative `/api/v1`, which
nginx proxies. CI builds with `REACT_APP_API_URL=/api/v1`. The name is kept from Create React App (Phase 11
moved to Vite): `vite.config.mjs` exposes variables starting with `VITE_` or `REACT_APP_`, and the code
reads them as `import.meta.env.REACT_APP_API_URL`. Use `import.meta.env.MODE === "development"` (or
`import.meta.env.PROD`), not `process.env.NODE_ENV`. Files that contain JSX end in `.jsx`.

Under Git Bash on Windows, set `MSYS_NO_PATHCONV=1` when passing a path-like value
(`REACT_APP_API_URL=/api/v1 npm run build`): otherwise Git Bash turns it into a Windows path.

---

## 8. Tests

### 8.1 Running

```bash
cd backend
python -m pytest                       # whole suite (pytest.ini: testpaths=tests, pythonpath=., -q)
python -m pytest tests/test_journals.py -k reverse
python -m pytest --cov --cov-report=term-missing   # coverage, as CI measures it (.coveragerc)
python -m flake8 --select=F --exclude=migrations . # lint, as CI runs it (undefined names, unused imports)
```

Coverage is measured over the application (`tests/`, `migrations/` and `scripts/` are left out); CI fails
under 70%. `pytest.ini` shows warnings instead of hiding them: a `DeprecationWarning` raised from this
project's own modules, and SQLAlchemy's `LegacyAPIWarning` (`Model.query.get()`: use `db.session.get()` or
`db.get_or_404()`), fail the run. Use `utils.clock.utcnow()`, not `datetime.utcnow()`.

`conftest.py` sets `DATABASE_URL=sqlite:///:memory:` if it is not set, because `app.py` builds a module-level
app at import time.

### 8.2 Fixtures and helpers (`tests/conftest.py`)

| Name | Kind | What it does |
|---|---|---|
| `app` | fixture | `create_app('testing')` with `UPLOAD_FOLDER` in `tmp_path`; in-memory SQLite, `db.create_all()`, `seed_reference_data()` |
| `client` | fixture | Flask test client |
| `login` | fixture | `login(username='admin', ip='10.0.0.1')` returns `{'Authorization': 'Bearer ...'}`; users `admin`, `manager`, `accountant`, `clerk`, `auditor` (one per default role), password `PASSWORD` |
| `review_and_post` | fixture | `review_and_post(entry, creator_headers)`: submit as the creator, approve and post as `manager` (or `admin` when the manager prepared it) |
| `create_entry` | fixture | `create_entry(lines=None, entry_date=None, post=False, headers=None, **extra)` creates a draft and optionally posts it through `review_and_post` |
| `balanced_lines(amount=100, debit_code='5410', credit_code='1111', **line_extra)` | helper | Two balanced lines on seeded accounts |
| `entry_payload(lines, entry_date=None, **extra)` | helper | Journal entry request body |
| `account_id(code)`, `make_app(**overrides)`, `seed_reference_data()`, `PASSWORD` | helpers | Import with `from tests.conftest import ...` |

`TestingConfig` sets `AUTH_TOKENS_IN_BODY=True`, `JWT_COOKIE_SECURE=False`, `CELERY_TASK_ALWAYS_EAGER=True`,
`METRICS_TOKEN='testing-metrics-token'` and an in-memory rate-limit store. Use a different `ip` in `login()`
when a test triggers the IP lockout; the account lockout (5 failures for one username, Phase 7) applies
from every IP. The `reverse_entry(entry_id, headers, **body)` fixture requests a reversal and has another
user approve and post it. `audit_logs` rejects `UPDATE`/`DELETE` in the test database too
(`utils/audit_guard.py`): a test cannot clean it up by hand.

### 8.3 PostgreSQL-only tests

| Variable | Tests | Requirements |
|---|---|---|
| `MIGRATION_TEST_DATABASE_URL` | `tests/test_migrations.py` runs on PostgreSQL instead of a SQLite file | An **empty, throw-away** database: the fixture drops everything in it before and after each test |
| `RESTORE_TEST_DATABASE_URL` | End-to-end `pg_dump` / `pg_restore` tests at the bottom of `tests/test_restore.py` | A user allowed to create databases and the PostgreSQL client tools on `PATH`; skipped otherwise |

```bash
MIGRATION_TEST_DATABASE_URL=postgresql://postgres:pw@localhost:5432/mig_test python -m pytest tests/test_migrations.py
RESTORE_TEST_DATABASE_URL=postgresql://postgres:pw@localhost:5432/restore_test python -m pytest tests/test_restore.py -rs
```

### 8.4 Frontend contract test

`tests/test_frontend_contract.py` parses `frontend/src/services/api.js` and checks that every
`api.get/post/put/delete/patch(...)` call matches a backend route and method, that every
`apiService.<group>.<method>` used in `frontend/src` is defined, and that the frontend's GET endpoints do
not crash. It is skipped when the frontend sources are absent. When you add or rename a route used by the
frontend, update `api.js` in the same change.

### 8.5 Frontend unit tests

Vitest (settings under `test` in `vite.config.mjs`: jsdom, globals) and React Testing Library;
`src/setupTests.js` loads `@testing-library/jest-dom/vitest`.

```bash
cd frontend
npm test            # watch mode
npm run test:ci     # once, as CI runs it
```

Tests live in `src/__tests__/` (and `src/components/__tests__/`). Mock `useAuth`
(`vi.mock('../contexts/AuthContext')` or `'../hooks/useAuth'`) to test a screen alone, and wrap it in
`LanguageProvider`, which returns the English text. A mocked default export is written
`vi.mock(path, () => ({ default: ... }))`. `api.test.js` replaces `api.defaults.adapter` to answer requests
without a server. `vi`, `describe`, `it` and `expect` are globals.

**Adding a page.** Add it to `APP_ROUTES` in `src/routes.jsx` with the permission its API needs
(`permission`, or `anyOf` when one of several is enough), and add the menu item in
`components/Layout/Navigation.jsx` with the same permission. `routes.test.jsx` fails when the menu and the
route table disagree: a link without a route, or a link shown to users the route would deny. Import
routing from `react-router` (v7), not `react-router-dom`.

### 8.6 Other notable tests

`test_permissions.py` (permission catalogue and role matrix), `test_performance.py` (query counts must
not grow with the number of rows: N+1 guard), `test_security.py`, `test_auth_state.py`,
`test_cookie_auth_2fa.py`, `test_observability.py`, `test_backup.py`, `test_backup_encryption.py`,
`test_api_packages.py` (the URLs, methods and endpoint names of the `reports`, `users` and `suppliers`
packages), `test_malformed_input.py` (sends malformed query strings and bodies to every `/api/v1` route:
none may answer 500), `test_e2e_core_flows.py`.

---

## 9. Continuous integration (`.github/workflows/ci.yml`)

Runs on pushes to `main` and on every pull request, with `permissions: contents: read`.

| Job | Steps |
|---|---|
| `backend` (Backend tests) | Python 3.11, `pip install -r requirements-dev.txt`, `flake8 --select=F --exclude=migrations .`, then `python -m pytest --cov --cov-fail-under=70` in `backend/` with `DATABASE_URL=sqlite:///:memory:` |
| `migrations` (Migrations on PostgreSQL) | `postgres:15` service; `pytest tests/test_migrations.py` with `MIGRATION_TEST_DATABASE_URL`; then `pytest tests/test_restore.py -rs` with `RESTORE_TEST_DATABASE_URL` (real backup/restore round trips) |
| `frontend` (Frontend tests and build) | Node 22, `npm ci`, `npm run lint` (ESLint, no warning allowed), `npm run test:ci` (Vitest), `npm run build` with `REACT_APP_API_URL=/api/v1`, then `npm run check:csp`: fails on an inline script or inline event handler in `build/index.html` (the CSP allows neither) |
| `audit` (Dependency audit) | `pip-audit -r requirements.txt` (fails on any known vulnerability in the production pins); in `frontend/`, `npm audit --omit=dev` (any advisory in what ships to the browser fails) and `npm audit --audit-level=moderate` (build tools included) |

The actions are on their current major versions (`checkout`, `setup-python`, `setup-node` v7, running on
Node 24).

---

## 10. Performance

- `backend/scripts/benchmark_reports.py` builds the schema with the migrations on a **local, empty**
  PostgreSQL database, seeds a ledger (default 100,000 lines) and times every report endpoint through the
  Flask app, counting SQL statements:

  ```bash
  cd backend
  python scripts/benchmark_reports.py --database-url postgresql://postgres:pw@localhost:5432/bench \
      --reset --lines 100000 --runs 10 --output bench.json
  ```

  `--reset` (required) drops every table in the target; `--allow-remote` is needed for a non-local host.
- Results, method and the changes that got every report under 1 s (p95) are in
  [docs/performance.md](performance.md).
- `tests/test_performance.py` fails when an endpoint's query count grows with the data. Use
  `selectinload` / grouped queries instead of per-row queries, and read organization settings through
  `posting_service.organization_settings()` (cached per request).

---

## 11. Coding conventions

- **Money is `Decimal`.** Use `posting_service.money()` (cents, `ROUND_HALF_UP`) or
  `actuals_service.to_money()`; never `float` for amounts that are stored or compared. JSON output
  converts at the edge.
- **Base currency.** Every journal line stores `base_debit` / `base_credit`; reports, budgets and
  dashboards read base amounts. Compute them with `apply_base_amounts()` or `create_system_entry()`.
- **One path to the ledger.** Post through `post_entry()` / `create_system_entry()`; compute actuals
  through `actuals_service`. Posted entries are never edited or deleted: they are reversed.
- **Audit everything that changes data.** Call `services.audit_service.log_audit_trail(table, record_id,
  action, old_values=..., new_values=..., commit=False)` before the single `db.session.commit()`, so the
  change and its audit row are committed or rolled back together. Without a user (`g.current_user` or
  `user_id=`) the event goes to the `ngo.security` logger instead of the table.
- **Errors.** Raise `PostingError(message, status)` from services for rule violations (400 invalid,
  403 segregation of duties / approval authority, 404 not found, 409 state conflict). Never return
  `str(e)` to the client; use `internal_error_reference(e)`.
- **Never print or log secrets**: no tokens, passwords, `Authorization` headers, permissions lists or full
  database URLs. Use `make_url(url).render_as_string(hide_password=True)` when a URL must be shown. Pass
  passwords to subprocesses through the environment (`PGPASSWORD`), never in arguments, and never use
  `shell=True`.
- **Validation.** New endpoints validate the body with a marshmallow schema and `@use_schema`
  (`unknown = RAISE` for strict bodies). Parse boolean query parameters with `parse_bool()`.
- **SQLAlchemy 2 style.** Prefer `db.session.get(Model, id)` to the legacy `Model.query.get(id)` still
  found in older code.
- **Time.** Timestamps are naive UTC (`datetime.utcnow()`); the beat schedule is UTC.
- **Numbering.** Create numbered documents with `utils/numbering.save_with_unique_number()`, which
  retries on a unique-number collision.

---

## 12. How to add a new endpoint

Example: an endpoint that lets finance staff close a cost center.

1. **Permission.** Use an existing permission, or add one to `PERMISSION_GROUPS` in
   `utils/permissions.py` and to the default roles that need it (`DEFAULT_ROLES` / `_FINANCE_WRITE`).
   Existing installations get it with `python database_setup.py sync-roles`.
2. **Schema.** Add a schema to `utils/schemas.py`:

   ```python
   class CostCenterCloseSchema(_Strict):
       reason = fields.Str(required=True, validate=validate.Length(min=3, max=500))
   ```

3. **Route.** In the blueprint (`api/cost_centers.py`), `@check_permission` first, then `@use_schema`:

   ```python
   @cost_centers_bp.route('/<int:cost_center_id>/close', methods=['POST'])
   @check_permission('cost_center_update')
   @use_schema(CostCenterCloseSchema)
   def close_cost_center(cost_center_id):
       cost_center = db.session.get(CostCenter, cost_center_id)
       if cost_center is None:
           return jsonify({'message': 'Cost center not found'}), 404
       # Data scope: use scope_service helpers when the record hangs off a project
       old = {'is_active': cost_center.is_active}
       cost_center.is_active = False
       log_audit_trail('cost_centers', cost_center.id, 'CLOSE', old_values=old,
                       new_values={'is_active': False, 'reason': request.validated_data['reason']},
                       commit=False)
       db.session.commit()
       return jsonify({'id': cost_center.id, 'is_active': cost_center.is_active})
   ```

4. **Business rules** go in a service when they are shared with other endpoints or jobs; raise
   `PostingError` there and let the app-wide handler answer.
5. **Data scope.** If the record belongs to a project, unit, grant or budget, call the matching
   `scope_service.require_*` helper (404 outside the scope) and filter lists with `filter_*`. For an
   organization-wide report add `@scope_service.organization_wide` under `@check_permission`.
6. **Ledger effects** go through `post_entry()` / `create_system_entry()`, never by inserting posted
   lines directly.
7. **Frontend.** Add the call to `frontend/src/services/api.js` (the contract test checks it).
8. **Tests.** Add a test file or cases under `backend/tests/` using `client`, `login` and, for journals,
   `create_entry` / `review_and_post`. Cover: success, 403 for a role without the permission, 400 for an
   invalid body, 404 outside the data scope, and the audit row.
9. **Migration.** If models changed, add a revision (section 5.4) and run the migration tests.
10. **Documentation.** Update the README section of the feature and, for new configuration, the
    `.env.production.example` and `docker-compose.prod.yml`.

### Checklist

| Item | Done when |
|---|---|
| Permission | `@check_permission('...')` (single quotes) is the first decorator; the permission is in `PERMISSION_GROUPS`; default roles updated; `sync-roles` noted for operators |
| Scope | Single records use `scope_service.require_*`; lists use `filter_*`; organization-wide data uses `@organization_wide` |
| Validation | Body validated by a schema with `@use_schema` (or explicit checks returning 400) |
| Segregation of duties | Approvals call `check_reviewer_id()` and, where the matrix applies, `approval_service.authorize()` |
| Audit trail | `log_audit_trail(..., commit=False)` before the commit, with old and new values |
| Money | `Decimal` / `money()`; base amounts on ledger lines |
| Errors | No `str(e)` in responses; `PostingError` or `internal_error_reference()` |
| Secrets | Nothing sensitive logged or returned |
| Rate limit | Authentication-like endpoints have `@limiter.limit(...)` |
| Tests | Success, permission, validation, scope and audit cases; `python -m pytest` passes |
| Frontend | `api.js` updated; contract test passes |
| Migration | Revision reviewed, `downgrade()` works, `test_migrations.py` passes on SQLite and PostgreSQL |
