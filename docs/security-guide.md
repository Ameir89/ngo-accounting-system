# Security guide

For the system administrator, the security reviewer and the internal auditor. It describes the security
controls as they are implemented, the configuration they depend on, what an operator must do before
go-live, and how to respond to incidents.

Related documents: [README](../README.md) (sections "Security, monitoring, background jobs and
performance" and "Accounting controls"), [deployment guide](deployment-guide.md),
[operations runbook](operations-runbook.md) (backups, restore, rollback), [developer guide](developer-guide.md).

Section 12 lists known gaps that an operator or reviewer should be aware of.

---

## 1. Architecture and trust boundaries

| Component | Exposure in `docker-compose.prod.yml` | Notes |
|---|---|---|
| `nginx` | Publishes `80` and `443` | Terminates TLS (`docker/nginx.conf`), serves the React build, proxies `/api/` to `backend:5000` |
| `backend` (gunicorn) | Internal network only | Runs as the non-root `appuser` (`docker/Dockerfile.backend`) |
| `celery`, `celery-beat` | Internal | Same image and secrets as the backend |
| `postgres` (15) | Internal | User `ngo_user`, password `DB_PASSWORD` |
| `redis` (7) | Internal | `--requirepass ${REDIS_PASSWORD}`; Celery broker and rate-limit store |
| `monitoring` (Prometheus) | `127.0.0.1:9090` only | No authentication on the Prometheus UI: reach it through an SSH tunnel (`ssh -L 9090:localhost:9090 <server>`) |

Data at rest: the PostgreSQL volume `postgres_data`, attachments in `./uploads`, backups in `./backups`,
logs in `./logs` (all on the host).

---

## 2. Authentication

### 2.1 Passwords (`backend/utils/validators.py`)

`validate_password()` requires at least 8 characters with an upper-case letter, a lower-case letter, a
digit and one of `!@#$%^&*(),.?":{}|<>`. It is applied when a user is created (`POST /api/v1/users`), on
password change (`POST|PUT /api/v1/auth/change-password`, `POST /api/v1/users/<id>/change-password`) and on
reset (`POST /api/v1/auth/reset-password`). The initial `admin` password (`ADMIN_PASSWORD`, used by
`database_setup.py create`) must also be at least 12 characters; without it a 20-character random password
is generated and printed once.

Passwords are stored with Werkzeug's `generate_password_hash` (Werkzeug 3.1, scrypt by default). There is
no password expiry, history or breached-password check.

Password changes and resets close every session of the user and revoke all their tokens. A self-service
change requires the current password.

**Temporary passwords (Phase 7).** A password chosen by somebody else must be replaced by its owner:
`users.must_change_password` is set by an administrator reset (`POST /users/<id>/reset-password`), by a
password an administrator sets for another user (`POST /users/<id>/change-password`), by a new account
(`POST /users`, unless the request sends `must_change_password: false`, for example for a service account)
and by the generated first `admin` password. Until the user changes it with `POST /auth/change-password`,
login and `GET /auth/me` return `password_change_required: true` and every permission-protected endpoint
answers `403 {code: "password_change_required"}`; the frontend shows a mandatory change screen. The change
ends every session, so the user then signs in with the new password. `users.password_changed_at` records
the last change.

### 2.2 Login throttling and lockout

| Control | Where | Value |
|---|---|---|
| Per-route rate limit on `/auth/login` and `/auth/login/2fa` | Flask-Limiter, `LOGIN_RATE_LIMIT` | `10 per minute;50 per hour` per client IP |
| Account lockout (Phase 7) | `services/session_service.py` | `LOGIN_MAX_FAILURES_PER_ACCOUNT` (default 5) failed logins (password or 2FA code) for one username within 15 minutes, **from any IP**, lock that account for 15 minutes (`429`, `code: account_locked`). Unknown usernames are counted the same way, so the answer does not reveal which accounts exist. The password is not checked while the account is locked. An administrator can unlock it: `POST /api/v1/users/<id>/unlock` (`ACCOUNT_UNLOCKED` in the audit log) |
| IP lockout | `services/session_service.py` | `LOGIN_MAX_FAILURES_PER_IP` (default 20) failed logins from one IP within 15 minutes lock that IP for 30 minutes (`429`, `code: ip_locked`). Higher than the account limit so that a few typos behind a shared office address do not lock everybody out. A successful login clears only that account's failures |
| `/auth/forgot-password` | Flask-Limiter + database counter | 5 per hour (limiter) and 3 reset requests per IP per hour |
| `/auth/reset-password`, `/auth/change-password`, `/auth/2fa/*` changes | Flask-Limiter | 10 per hour |
| nginx | `docker/nginx.conf` | `/api/` 10 r/s (burst 20); `/api/v1/auth/login` 1 r/s (burst 5) per IP |

The client IP is `request.remote_addr`. Behind nginx set `TRUSTED_PROXY_COUNT=1` (the production compose
does) so `ProxyFix` takes it from `X-Forwarded-For`; the header is never read directly, so clients cannot
spoof their IP to escape the lockout. Rate-limit counters live in `RATELIMIT_STORAGE_URI`, else `REDIS_URL`,
else process memory (per worker).

The login answers `Invalid credentials` for both unknown users and wrong passwords. The forgot-password
endpoint always answers with the same message (no e-mail enumeration).

### 2.3 Sessions and token revocation

- Login creates a database session (`user_sessions`, id from `secrets.token_urlsafe(32)`); a user keeps at
  most 3 open sessions (the oldest is closed). Access tokens last `JWT_ACCESS_MINUTES` (default 30) and
  refresh tokens `JWT_REFRESH_DAYS` (default 7); the session lasts as long as the refresh token.
- On every request `services/token_service.is_token_revoked()` rejects a token when its `jti` is in
  `token_blocklist`, when its session has been revoked, or when it was issued before the user's
  `user_token_revocations.revoked_before`.
- What revokes what:

| Event | Endpoint | Effect |
|---|---|---|
| Logout | `POST /api/v1/auth/logout` | Closes the session, blocklists the access token, clears the cookies (even with an expired token) |
| Log out everywhere | `POST /api/v1/auth/logout-all` | Closes every session, revokes every token issued so far |
| End one other session | `DELETE /api/v1/auth/sessions/<session_id>` | Closes that session |
| Password change / reset (self or admin) | see 2.1, `POST /api/v1/users/<id>/reset-password` | All sessions and tokens revoked |
| Deactivation | `PUT /api/v1/users/<id>` with `is_active: false` | All sessions and tokens revoked; inactive users get `401` everywhere |
| Admin 2FA reset | `POST /api/v1/users/<id>/two-factor/reset` | 2FA removed, all sessions and tokens revoked |

- `GET /api/v1/auth/sessions` lists a user's own sessions (IP, user agent, last activity).
- Revocation state is in the database, so it is consistent across gunicorn workers and restarts. Expired
  rows are removed hourly by `tasks.cleanup_auth_state` (or `python database_setup.py cleanup`).

### 2.4 Browser sessions: httpOnly cookies and CSRF

Configured in `backend/config.py`:

| Setting | Value |
|---|---|
| `JWT_TOKEN_LOCATION` | `['headers', 'cookies']` (a `Bearer` header is checked first) |
| `JWT_COOKIE_SECURE` | `true` by default (env); `DevelopmentConfig` defaults to `false` |
| `JWT_COOKIE_SAMESITE` | `Lax` by default (env) |
| `JWT_COOKIE_CSRF_PROTECT`, `JWT_CSRF_IN_COOKIES` | `True` (double-submit) |
| Access cookie path / refresh cookie path | `/api/` / `/api/v1/auth/` |

Tokens are set as httpOnly cookies, so page scripts (and an XSS) cannot read them. Every cookie-authenticated
POST/PUT/PATCH/DELETE must send the readable `csrf_access_token` cookie value in `X-CSRF-TOKEN`
(`csrf_refresh_token` for `/auth/refresh`); the frontend does this.

`AUTH_TOKENS_IN_BODY` (default `false`) adds the tokens to the login and refresh JSON for scripts and
integrations. Keep it off in production unless an integration needs it: a token returned in the body can be
stored and stolen by the client.

### 2.5 Password reset

`POST /api/v1/auth/forgot-password` stores only the SHA-256 of a random token (`secrets.token_urlsafe(32)`),
invalidates earlier unused tokens of the user, and e-mails a link valid for 60 minutes. The token is
single-use. E-mail needs `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME` and `MAIL_PASSWORD`; the link is
`FRONTEND_URL/reset-password?token=...`.

The frontend (Phase 7) has the "Forgot your password?" link on the login page (`/forgot-password`) and the
page the e-mail opens (`/reset-password`). That page removes the token from the address bar as soon as it
loads, so it does not stay in the browser history; `Referrer-Policy: strict-origin-when-cross-origin`
keeps it out of `Referer` headers.

---

## 3. Two-factor authentication (TOTP)

Implementation: `backend/services/two_factor_service.py`, endpoints in `backend/api/auth.py` and
`backend/api/users/` (`accounts.py`, `roles.py`).

| Aspect | Implementation |
|---|---|
| Algorithm | TOTP (RFC 6238, `pyotp`), 30-second step, 6 digits, accepts the previous/next step for clock drift |
| Replay | The step of the last accepted code is stored (`two_factor_last_step`); the same or an earlier step is refused |
| Secret at rest | Encrypted with Fernet using `TWO_FACTOR_ENCRYPTION_KEY`; without it, a key derived from `SECRET_KEY` (SHA-256 of `'2fa:' + SECRET_KEY`) |
| Setup | `POST /auth/2fa/setup` (pending secret, otpauth URI, QR code), then `POST /auth/2fa/enable` with a valid code |
| Recovery codes | 10 random codes (`XXXXX-XXXXX`), shown once, stored as password hashes, each usable once; `POST /auth/2fa/recovery-codes` replaces them (needs password + code) |
| Login | Password step returns `requires_2fa` and a signed `mfa_token` valid for `MFA_TOKEN_MAX_AGE` (300 s); `POST /auth/login/2fa` with `code` or `recovery_code`. The token is bound to the password hash, so a password change invalidates pending challenges |
| Disable | `POST /auth/2fa/disable` needs the password and a current code; refused when the role requires 2FA |
| Role requirement | `PUT /api/v1/users/roles/<id>/two-factor` (`user_admin`) with `{"required": true}`. Users of that role get `403 two_factor_setup_required` from every permission-protected endpoint until they enable 2FA |
| Admin reset | `POST /api/v1/users/<id>/two-factor/reset` (`user_admin`): disables 2FA and ends all sessions; audited as `TWO_FACTOR_RESET` with `reset_by` |
| Audit actions | `TWO_FACTOR_ENABLED`, `TWO_FACTOR_DISABLED`, `2FA_CODES_RENEWED`, `2FA_RECOVERY_USED`, `LOGIN_2FA_FAILED`, `TWO_FACTOR_RESET` |

`ProductionConfig` refuses to start when `TWO_FACTOR_ENCRYPTION_KEY` is set but is not a valid Fernet key.
Generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set it **before** anyone enables 2FA and keep a copy in the secret store. Losing or changing it (or, when
it is unset, changing `SECRET_KEY`) makes every stored secret undecryptable: those users can no longer
log in with a code and must use a recovery code or be reset by an administrator. There is no key-rotation
tool (one key, no `MultiFernet`).

**Recommendation:** require 2FA for the Administrator and Financial Manager roles, and for any custom role
holding `user_admin`, `journal_post`, `journal_approve`, `voucher_approve` or `system_admin`.

---

## 4. Authorization

### 4.1 Permission model

- Each role has a JSON list of permission names (`roles.permissions`); `'*'` means every permission.
- Every protected endpoint is decorated with `@check_permission('<name>')` (`backend/utils/decorators.py`),
  which also enforces "active user" and the 2FA role requirement.
- The catalogue is `PERMISSION_GROUPS` in `backend/utils/permissions.py`; a test fails if an endpoint
  checks a permission that is not declared.
- `user_admin` allows managing other users' roles, status and passwords, roles and 2FA requirements.
  `system_admin` protects backups (`POST /api/v1/data-exchange/backup/database`,
  `GET /api/v1/data-exchange/backups`) and `GET /api/v1/organization/backup-settings` /
  `GET /api/v1/organization/system-health`.

### 4.2 Default roles

| Role | Scope of permissions |
|---|---|
| Administrator | `'*'` (everything, including users and system settings) |
| Financial Manager | All `*_read` except `user_read`, plus finance write permissions: post/approve/reverse journals, periods and year-end close, FX revaluation, treasury approvals, budgets, grants, donors, suppliers, payments, assets, procurement, imports. No user or system administration |
| Accountant | Prepares journal drafts, supplier invoices, vouchers and advances; reads finance data. Cannot approve or post |
| Program Manager | Projects (update, MEL), requisitions (create and approve), goods receipts, delegation; reads related data |
| Procurement Officer | Suppliers, RFQs and quotations, purchase orders, goods receipts |
| Data Entry Clerk | Journal drafts only (create/update), attachments |
| Auditor | Every `*_read` permission, including `audit_read` and `user_read`; no write access |

After an upgrade, `python database_setup.py sync-roles` rewrites the permissions of these named roles
to the defaults; custom roles are not changed. The `Administrator` role cannot be modified through the API.

### 4.3 Data scope by organizational unit

`PUT /api/v1/governance/users/<id>/scope` (`org_unit_manage`) sets `org_unit_id` and `data_scope`
(`all` or `unit`). A `unit` user sees only projects of their unit and its sub-units and the grants,
budgets, requisitions, orders and journal entries tied to those projects (plus entries they prepared).
Records outside the scope return `404`; organization-wide reports and the dashboard return `403`
(`services/scope_service.py`). Existing users keep `all`. Section 12 lists endpoints that do not apply the
scope.

### 4.4 Segregation of duties and maker-checker

- Journal entries: draft -> submitted -> approved -> posted (`backend/api/journals.py`). The preparer
  (`created_by`) can neither approve, reject nor post the entry while the organization setting
  `enforce_segregation_of_duties` is on (default). Entries whose base total reaches
  `journal_approval_threshold` (default `0`: all entries) must be approved before posting.
- Posted entries cannot be edited, deleted or un-posted (`/unpost` answers `410`); they are reversed.
  **Reversals need a second person (Phase 7):** with `enforce_segregation_of_duties` on,
  `POST /journal-entries/<id>/reverse` creates the reversal *submitted* (`pending_review: true`); another
  user approves it (above `journal_approval_threshold`) and posts it, like any manual entry. A rejected
  reversal can be resubmitted or deleted, not edited. With the setting off the reversal is posted at once.
- Supplier invoices, vouchers, advances, purchase orders, requisitions and budgets apply the same
  "not the preparer" rule in their approval paths (`check_reviewer_id`, `ap_service`,
  `procurement_service`, `api/budgets.py`).
- The approval matrix and delegations (`services/approval_service.py`) restrict who may approve by
  document type, amount band and unit; a delegate can never approve a document prepared by the person they
  act for. Each matrix authorization is audited (`AUTHORIZE`, with `on_behalf_of`).
- Attachments can be required before approval (`attachment_required_types`,
  `attachment_required_threshold`).

**Auditor check:** confirm that `enforce_segregation_of_duties` is on and review who holds both
`journal_create` and `journal_post`, and who holds `user_admin` (section 4.5).

### 4.5 User and role administration (Phase 7)

Whoever manages users and roles can only hand out, or act on accounts that hold, permissions they hold
themselves (`utils/permissions.py`, `api/users/guards.py`). A full administrator (`'*'`) is not limited. For
anybody else, `403 {code: "privilege_escalation", missing_permissions}` answers an attempt to:

- create or edit a role with a permission they lack (or `'*'`), or edit a role stronger than them;
- create a user with, or move a user to, such a role;
- edit, deactivate, reset the password or 2FA of, or unlock an account stronger than them;
- change the data scope of such an account (`PUT /governance/users/<id>/scope`), which also needs an
  organization-wide scope, so a unit-scoped user cannot widen their own.

Role permission lists accept only real permission names (`ALL_PERMISSIONS`) or `'*'`: anything else is
refused with `400 unknown_permissions`. `user_admin` therefore no longer equals full administration, but it
still lets its holder manage every account up to their own level: grant it to few people and require 2FA.

---

## 5. Audit trail

`services/audit_service.log_audit_trail()` writes rows to `audit_logs`: user, table, record id, action,
old and new values (JSON), timestamp (UTC), IP address and user agent.

| Category | Actions recorded (examples) |
|---|---|
| Authentication | `LOGIN_SUCCESS`, `LOGIN_FAILED` (known users), `LOGIN_2FA_FAILED`, `TOKEN_REFRESHED`, `LOGOUT`, `LOGOUT_ALL_SESSIONS`, `SESSION_TERMINATED`, `PASSWORD_CHANGED`, `PASSWORD_CHANGE_FAILED`, `PASSWORD_RESET_REQUESTED`, `PASSWORD_RESET_COMPLETED`, `PASSWORD_RESET`, 2FA actions (section 3) |
| Users and roles | `INSERT` / `UPDATE` on `users` and `roles` (including role changes and activation), `SCOPE`, `TWO_FACTOR_RESET` |
| Journals | `INSERT`, `UPDATE`, `SUBMIT`, `APPROVE`, `REJECT`, `POST`, `REVERSED`, `DELETE` (drafts), `AUTHORIZE` |
| Other documents | Creation, approval, posting and deletion of invoices, vouchers, advances, budgets, grants, procurement documents, attachments (with SHA-256), periods and year-end close |

- Financial changes are written with `commit=False` in the same transaction as the change: both are
  committed or neither is.
- Events without a known user (for example a failed login with an unknown username, or an invalid
  reset token) cannot be stored (`audit_logs.user_id` is NOT NULL); they go to the `ngo.security` logger
  instead. Collect the application logs to keep them.
- **Append-only, enforced by the database (Phase 7):** no API endpoint or job updates or deletes
  `audit_logs`, and migration 0009 adds triggers that reject `UPDATE`, `DELETE` and `TRUNCATE` on the table
  for everybody, the superuser included (`audit_logs is append-only`). A superuser or the table owner can
  still drop the triggers (a DDL statement, visible in the PostgreSQL log), so in production the
  application should also connect as the least-privilege role of section 6.4, which has only `SELECT` and
  `INSERT` on `audit_logs` and cannot run DDL. `db.create_all()` (tests, first setup) installs the same
  triggers (`utils/audit_guard.py`).
- Read access: `audit_read` (Administrator, Auditor) via `GET /api/v1/audit/logs`, `/logs/<id>`,
  `/analytics`, `/user-activity/<user_id>`, `/security-alerts`, `/export`.
- Backups include `audit_logs`; the restore check compares its row count with the manifest.

---

## 6. Secrets and configuration

### 6.1 Variables

The template is `.env.production.example`; copy it to `.env` (read by Docker Compose for `${...}`
substitution) and replace every `CHANGE_ME`. Never commit `.env` or `.env.production` (both are in
`.gitignore`).

| Variable | Mandatory | Used for |
|---|---|---|
| `SECRET_KEY` | Yes (startup refused if missing/weak) | Signing the 2FA login challenge; derives the 2FA key when `TWO_FACTOR_ENCRYPTION_KEY` is unset |
| `JWT_SECRET_KEY` | Yes (startup refused if missing/weak) | Signing access and refresh tokens |
| `DB_PASSWORD` | Yes | PostgreSQL `ngo_user` password, used in every service's `DATABASE_URL` |
| `REDIS_PASSWORD` | Yes | Redis `requirepass`, broker and rate-limit URLs |
| `TWO_FACTOR_ENCRYPTION_KEY` | Strongly recommended (startup refused if malformed) | Fernet key for TOTP secrets |
| `METRICS_TOKEN` | Needed for monitoring | Bearer token for `/metrics`; empty disables the endpoint |
| `CORS_ORIGINS` | Only for cross-origin frontends | Comma-separated explicit origins; never `*` |
| `FORCE_HTTPS` | Set `true` once TLS works | HTTPS redirect and HSTS from the backend |
| `TRUSTED_PROXY_COUNT` | `1` behind nginx | Correct client IP for lockout and rate limits |
| `JWT_COOKIE_SECURE` | Keep `true` | `false` only for a plain-HTTP test install |
| `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD` | For e-mail | Password-reset e-mails (API), alerts (worker) |
| `SENTRY_DSN` | Optional | Error reporting (section 9) |
| `ADMIN_PASSWORD` | Optional | Initial `admin` password for `database_setup.py create` |
| `RESTORE_DRILL_DATABASE_URL` | Optional | Weekly restore drill target (contains a password) |
| `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DATABASE_URL` | Recommended (Phase 7) | Least-privilege application role (section 6.4) |
| `TWO_FACTOR_PREVIOUS_KEYS` | Only while rotating | Old 2FA keys still accepted for reading (section 6.3) |
| `LOGIN_MAX_FAILURES_PER_ACCOUNT`, `LOGIN_MAX_FAILURES_PER_IP` | Optional | Lockout limits (defaults 5 and 20, section 2.2) |

`docker-compose.prod.yml` passes these to the backend, the worker and beat through one shared block
(`x-app-environment`). A variable that is not in that block does not reach the containers.

### 6.2 Production validation (`backend/config.py`)

`ProductionConfig.init_app()` (used when `FLASK_ENV=production`, as in the production compose for the
backend, worker and beat) refuses to start when:

- `SECRET_KEY` or `JWT_SECRET_KEY` is missing, shorter than 32 characters, or contains `your-`, `change`,
  `example`, `secret-key` or `placeholder` (case-insensitive). Generate values with
  `python -c "import secrets; print(secrets.token_urlsafe(64))"`;
- `TWO_FACTOR_ENCRYPTION_KEY` is set but is not a valid Fernet key (the template value `CHANGE_ME` is
  refused, so it must be replaced).

It does not check database, Redis, mail or metrics secrets. If `FLASK_ENV` is not set, `app.py` uses the
development configuration (debug on, random keys): always set `FLASK_ENV=production` on servers.

### 6.3 Rotation

Rotate after staff changes, after any suspected leak, and on a schedule set by your policy.

| Secret | How | What it invalidates |
|---|---|---|
| `JWT_SECRET_KEY` | New value in `.env`, recreate `backend`, `celery`, `celery-beat` | Every access and refresh token: all users sign in again |
| `SECRET_KEY` | Same | Pending 2FA login challenges (users repeat the password step). If `TWO_FACTOR_ENCRYPTION_KEY` is **not** set, every 2FA secret becomes unreadable: set a dedicated key first |
| `TWO_FACTOR_ENCRYPTION_KEY` | (Phase 7) Put the current key in `TWO_FACTOR_PREVIOUS_KEYS` and a new Fernet key in `TWO_FACTOR_ENCRYPTION_KEY`, recreate `backend`, `celery`, `celery-beat`, then run `docker compose -f docker-compose.prod.yml exec backend python database_setup.py rotate-2fa-key`. It re-encrypts every secret with the new key and reports secrets no key could read. Then remove the old key from `TWO_FACTOR_PREVIOUS_KEYS` and recreate the services again | Nothing, if done in this order. Secrets that no configured key can read need a 2FA reset (`POST /users/<id>/two-factor/reset`) |
| `DB_PASSWORD` | `POSTGRES_PASSWORD` only applies when the volume is first initialised. First run `ALTER USER ngo_user WITH PASSWORD '...'` in PostgreSQL, then update `.env` (and `RESTORE_DRILL_DATABASE_URL`), then recreate the services | Open database connections (services restart); no user impact |
| `REDIS_PASSWORD` | Update `.env`, recreate `redis`, `backend`, `celery`, `celery-beat` together | Rate-limit counters may reset; queued tasks stay in the Redis volume |
| `METRICS_TOKEN` | Update `.env`, regenerate `monitoring/prometheus.yml` (written by `scripts/deploy-production.sh`), restart `backend` and `monitoring` | Prometheus scraping until both sides match |
| `MAIL_PASSWORD`, `SENTRY_DSN` | Update and restart | Nothing for users |
| User passwords | Users change them; admins use `POST /users/<id>/reset-password` | That user's sessions |


### 6.4 Least-privilege database role (Phase 7)

The PostgreSQL image makes `ngo_user` a superuser, which ignores every grant. Run the application as a
separate role instead:

1. Create the role once (as `ngo_user`):
   `docker compose -f docker-compose.prod.yml exec -T postgres psql -U ngo_user -d ngo_accounting -v app_password="$APP_DB_PASSWORD" -f - < backend/scripts/db/least_privilege.sql`
2. In `.env` set `APP_DB_USER=ngo_app`, `APP_DB_PASSWORD` and
   `APP_DATABASE_URL=postgresql://ngo_app:<password>@postgres:5432/ngo_accounting`.
3. Deploy. `scripts/deploy-production.sh` runs `python database_setup.py grant-app-role ngo_app` after every
   migration: data access on every table (`SELECT`, `INSERT`, `UPDATE`, `DELETE`), sequences, no `CREATE`
   on the schema, only `SELECT`/`INSERT` on `audit_logs`, read-only `alembic_version`, and default
   privileges for tables that later migrations add. The command refuses a superuser or the owner itself.

The backend, worker and beat then connect with `APP_DATABASE_URL`; migrations, backups and restores keep
using the owner (`DATABASE_OWNER_URL`, built from `DB_PASSWORD`). Checked on PostgreSQL 16: the role
reads and writes data, `UPDATE`/`DELETE`/`TRUNCATE` on `audit_logs`, `CREATE TABLE` and `DROP TRIGGER`
are refused.

---

## 7. Transport security

- **TLS** is terminated by nginx (`docker/nginx.conf`): TLS 1.2 and 1.3, certificate at
  `./nginx/ssl/cert.pem` and key at `./nginx/ssl/key.pem` (mounted read-only); port 80 redirects to HTTPS.
  Replace the placeholder `server_name your-domain.com www.your-domain.com`.
- **`FORCE_HTTPS=true`** makes the backend (Flask-Talisman) redirect HTTP to HTTPS and send HSTS. Enable it
  once TLS works end to end; `TRUSTED_PROXY_COUNT=1` lets the backend see the original scheme.
- **Secure cookies:** auth cookies carry `Secure` (`JWT_COOKIE_SECURE=true`), so login only works over
  HTTPS.
- **Security headers:**
  - Backend (Talisman, on API responses): `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`,
    `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`.
  - nginx (`http` block): `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`,
    `Referrer-Policy: no-referrer-when-downgrade`, `Strict-Transport-Security: max-age=31536000; includeSubDomains`,
    `X-XSS-Protection`. These are not sent on the SPA and static-file responses (section 12).
- **CORS** (`utils/cors_config.py`): credentials are allowed, so origins are always an explicit list from
  `CORS_ORIGINS`. With nginx serving the frontend and `/api` on the same origin, leave it empty.
- **Internal traffic** between containers (backend to PostgreSQL and Redis) is not encrypted; it stays
  on the `ngo-network` bridge.

---

## 8. File uploads and attachments

`backend/services/attachment_service.py`, `backend/api/attachments.py`:

- Allowed extensions only: `pdf, png, jpg, jpeg, gif, xlsx, xls, csv, docx, doc, txt`.
- Maximum size `MAX_ATTACHMENT_BYTES` (default 10 MB); the request limit `MAX_CONTENT_LENGTH` is that plus
  1 MB. nginx allows up to 100 MB (`client_max_body_size`), the backend enforces the smaller limit.
- Stored under `UPLOAD_FOLDER/attachments` with a random name (`uuid4().<ext>`); the original name is
  reduced with `os.path.basename` and kept only in the database, with size, MIME type and SHA-256.
- Downloads are sent with `Content-Disposition: attachment` (never rendered inline) and `nosniff`.
- Permissions: `attachment_read`, `attachment_upload`, `attachment_delete`. Attachments of posted entries
  and of approved invoices, vouchers and advances cannot be deleted. Uploads and deletions are audited.
- Data scope (Phase 7): a unit-scoped user reaches only the attachments of documents they can see (a
  journal entry visible to them, or a document they prepared or that is tied to one of their projects).
  Others answer `404`, without revealing the document.
- There is no content inspection or malware scanning; the stored MIME type is the one the browser sent.
  Scan the uploads folder on the host if your policy requires it.
- Put `./uploads` on a persistent volume and include it in backups (the backup job archives it).

---

## 9. Monitoring endpoints and logging

| Endpoint | Protection | Content |
|---|---|---|
| `/metrics` | `Authorization: Bearer <METRICS_TOKEN>`, compared in constant time; `404` when no token is set | Prometheus metrics by route template (no ids, no user data). Not proxied by nginx: Prometheus scrapes `backend:5000` inside the network |
| `/health`, `/api/v1/health` | None for the short answer (Phase 7) | `status`, `database`, `timestamp`; `503` when the database does not answer. Version, CPU and memory only with `Authorization: Bearer <METRICS_TOKEN>` |
| `/api/docs` | None | List of API prefixes |

- Request logs (`LOG_FORMAT=json` in production compose) contain method, route template, status,
  duration and user id; never bodies, headers, tokens or query strings. JWT errors log only the subject.
- Error responses contain only a `request_id`; the traceback is in the log under that id.
- **Sentry** (`SENTRY_DSN`): `send_default_pii=False`, `max_request_body_size='never'`; `before_send`
  removes cookies, request bodies, query strings and headers whose names match password, secret, token,
  authorization, cookie, csrf, api key or code, scrubs such keys in `extra`, and keeps only the user id.
  `SENTRY_TRACES_SAMPLE_RATE` defaults to `0`.
- Application logs are written to `./logs` (rotating file) and, in production, warnings to syslog. They
  include IP addresses and user ids; protect them like audit data.

---

## 10. Backups

Backups contain **all financial data, user accounts (password hashes, encrypted 2FA secrets, hashed
recovery codes), the audit trail and every attachment**. Treat them as the most sensitive files on the
server.

How they are made (`backend/services/backup_service.py`):

- `pg_dump --format=custom --no-owner` runs with `subprocess.run()` and an argument list (no shell), with
  the password in the `PGPASSWORD` environment variable, never on the command line or in logs.
- The dump runs on an exported snapshot; the manifest `backup_<stamp>.json` records SHA-256 checksums of the
  dump and the `_uploads.tar.gz` archive, the Alembic revision, row counts and posted ledger totals.
- Retention (`BACKUP_RETENTION_DAYS`) only deletes files named `backup_*.dump` and their companions.
- Triggered by the `daily-backup` job, `python database_setup.py backup`, the deploy script, or
  `POST /api/v1/data-exchange/backup/database` (`system_admin`).

Encryption and signing (Phase 8, `backend/services/backup_crypto.py`), when `BACKUP_ENCRYPTION_KEY` is set:

- The dump and the uploads archive are encrypted with AES-256-GCM in 1 MiB chunks. Each chunk has its own
  nonce (random prefix, chunk counter, last-chunk flag) and tag, and the file header is authenticated with
  every chunk, so a changed, reordered or truncated file fails to decrypt. The plaintext dump exists only
  until it is encrypted (in the backup folder, mode `600`); a failed encryption deletes it.
- The manifest is signed with HMAC-SHA256 over its canonical JSON. It holds the checksums of both files,
  so a valid signature covers the whole backup set: without the key nobody can swap a dump or edit the
  recorded row counts and totals unnoticed.
- File and signing keys are derived from `BACKUP_ENCRYPTION_KEY` with HKDF. The manifest names the key by
  `key_id` (a hash). `BACKUP_PREVIOUS_KEYS` keeps older backups restorable after a key change.
- `BACKUP_REQUIRE_ENCRYPTION=true` refuses to make a backup without a key, and the daily check alerts
  when the newest backup is not encrypted. The production example sets it. A malformed key stops the
  backend from starting, and the deploy script refuses `CHANGE_ME`.

Restores (`backend/services/restore_service.py`, `backend/scripts/restore_backup.py`): the manifest
signature is checked first (a signed manifest needs its key; while a key is configured an unsigned manifest
is refused unless `--allow-unsigned` is given for a backup made before encryption was turned on); encrypted
files are decrypted into a private temporary folder (`RESTORE_WORK_FOLDER`, default the system temporary
folder), removed afterwards; checksums are
verified before anything is restored; `pg_restore` / `psql` run without a shell with `PGPASSWORD`; the target database must be
empty and the uploads target folder empty; archives containing path traversal or links are refused; row
counts and ledger totals are compared with the manifest.

Operator duties:

1. Restrict `./backups` on the host: owned by the container user, mode `700` for the folder (`600` for
   files); only administrators may read it. The backup service sets each dump, archive and manifest to mode `600`.
2. Set `BACKUP_ENCRYPTION_KEY` (and keep `BACKUP_REQUIRE_ENCRYPTION=true`): the files leaving the
   server are then already encrypted. The off-site procedure is in the
   [operations runbook](operations-runbook.md), section 3.4.
3. Keep `BACKUP_ENCRYPTION_KEY` and `TWO_FACTOR_ENCRYPTION_KEY` (needed to use restored 2FA secrets) in a
   secret store separate from the backups. **A lost backup key makes the encrypted backups unusable**: keep
   at least two copies (for example the password manager and a sealed copy with the director).
4. The signature detects tampering by anyone without the key; it cannot stop someone deleting backups.
   Keep off-site copies write-once or versioned.
5. The restore scripts read database URLs from environment variables (`RESTORE_TARGET_DATABASE_URL`,
   `RESTORE_DRILL_DATABASE_URL`, `DATABASE_URL`), so passwords stay off the command line. `--target` and
   `--source` still exist: avoid them on shared hosts.
6. `RESTORE_DRILL_DATABASE_URL` must point to a database used for nothing else: the weekly drill empties it.

---

## 11. Dependency auditing

From the README ("Dependency audit"):

- **Python.** `pip-audit` on the pinned `requirements.txt` found known vulnerabilities in Flask, Werkzeug,
  PyJWT, cryptography, gunicorn (request smuggling), Pillow, bleach, marshmallow and python-dotenv. They
  are pinned to fixed versions now.
- **Pillow.** One Pillow advisory (CVE-2026-137940) has no fixed release yet. Pillow is only used to write
  QR codes and PDFs from data the server generates.
- **Frontend.** axios is raised to 1.23. Phase 10 moved routing from react-router-dom 6 to react-router
  7.18.8, which fixes the remaining react-router advisories (open redirect through `<Link>` / `navigate`,
  SSR hydration). `npm audit --omit=dev` reports no vulnerabilities.
- **Build tooling.** Since Phase 11 (Vite instead of `react-scripts`) the full `npm audit` has no high or
  critical finding. Since Phase 12 (Tailwind CSS 4; `@tailwindcss/typography`, which nothing used, removed)
  it has none at all: the two moderate `postcss-selector-parser` findings are gone.

CI runs both on every push and pull request (the `audit` job in `.github/workflows/ci.yml`):

- `pip-audit -r requirements.txt` fails on any known vulnerability in the production pins, except the
  Pillow advisory above, which is ignored by its ID until a fixed release exists.
- `npm audit --omit=dev` fails on any advisory, of any level, in the packages that ship in the browser
  build (gate `critical` until Phase 10, `high` in Phase 10, any level since Phase 11).
- `npm audit --audit-level=moderate` fails on a moderate, high or critical advisory in the build tools as
  well (gate `high` in Phase 11, `moderate` since Phase 12).
- `npm run check:csp` fails the build when `build/index.html` holds an inline script or event handler,
  which the Content-Security-Policy would block (Dockerfile and CI).
- Phase 9 removed the one critical runtime finding: `recharts` 3.5 listed `eslint` (and through it
  `cross-spawn`, `minimatch`, `js-yaml`, `flatted`) as a runtime dependency. 3.11 does not, and
  `react-scripts` is now a development dependency.

Run them by hand too before a release, without the exception, to see whether it can be dropped:

```bash
pip-audit -r requirements.txt
cd frontend && npm audit --omit=dev
```

Container images: `postgres:15`, `redis:7-alpine` and `nginx:alpine` are floating tags and
`prom/prometheus:latest` is unpinned; pull and redeploy regularly to pick up security fixes, and pin
digests if your change process requires reproducible images.

---

## 12. Known gaps and weaknesses

Found while verifying this guide against the code. Each needs either a code change or a compensating
control.

| # | Area | Finding | Compensating control until fixed |
|---|---|---|---|
| 1 | nginx headers | **Fixed in Phase 6 and 7:** the security headers are repeated in every nginx block, and nginx sends a Content-Security-Policy: scripts only from the site (`script-src 'self'`; the build uses `INLINE_RUNTIME_CHUNK=false` and `index.html` has no inline script, which CI checks), API calls only to the site, Google Fonts for fonts. Inline styles stay allowed (`style-src 'unsafe-inline'`, used by React components). The old service worker, which answered requests from a cache and would have been blocked by the policy, is retired: `sw.js` only unregisters itself and clears its cache, and `boot.js`/`sw.js` are served with `Cache-Control: no-cache` | — |
| 2 | Prometheus | **Fixed in Phase 6:** port 9090 is bound to `127.0.0.1` | — |
| 3 | `user_admin` | **Fixed in Phase 7** (section 4.5): no one can grant or act on permissions they do not hold; unknown permission names are refused. `user_admin` still manages every account up to its holder's level | Grant `user_admin` to few people; require 2FA |
| 4 | Data scope | **Fixed in Phase 6 and 7:** attachments follow the document's data scope (list, upload, download, delete answer `404` outside it); the trial balance and statement exports and `/parallel-run/compare` require an organization-wide scope | — |
| 5 | Reversals | **Fixed in Phase 7:** with segregation of duties on, a reversal is submitted and another user posts it (section 4.4) | — |
| 6 | Lockout | **Fixed in Phase 7:** per account (5 failures, any IP, 15 minutes) and per IP (20 failures, 30 minutes); administrators can unlock. A known username can still be locked on purpose by someone guessing it (denial of service for 15 minutes) | 2FA for privileged roles; nginx rate limits; unlock from User Management |
| 7 | Password reset e-mail | **Fixed in Phase 6 and 7:** `FRONTEND_URL` reaches the backend, and the frontend has the forgot-password and reset-password pages | — |
| 8 | Temporary passwords | **Fixed in Phase 7:** passwords set by an administrator must be changed at the next login (section 2.1) | — |
| 9 | Audit immutability | **Fixed in Phase 7:** triggers reject `UPDATE`/`DELETE`/`TRUNCATE` on `audit_logs`; a least-privilege application role is available (section 6.4). The table owner can still drop the triggers | Use the application role; ship logs and backups off the server |
| 10 | Error text | **Fixed in Phase 7:** import/export/template/validation handlers answer with a `request_id`; only file-format errors (missing columns, bad values) are described. `validate_request` no longer catches errors raised by the view itself (they used to come back as `400` with the exception text) | — |
| 11 | Backups | **Fixed in Phase 8:** with `BACKUP_ENCRYPTION_KEY` the dump and uploads archive are encrypted (AES-256-GCM) and the manifest is signed (HMAC-SHA256); restores check the signature and refuse unsigned sets while a key is configured (section 10). Whoever holds the key (the server) can still read and re-sign backups | Keep the key off the backup storage; versioned off-site copies |
| 12 | Session lifetime | **Fixed in Phase 7:** a session lasts as long as the refresh token (`JWT_REFRESH_DAYS`) | — |
| 13 | 2FA key | **Fixed in Phase 7:** `TWO_FACTOR_PREVIOUS_KEYS` and `database_setup.py rotate-2fa-key` (section 6.3) | — |
| 14 | Public health data | **Fixed in Phase 7:** the anonymous health check returns only status, database and time; details need the metrics token. **Phase 8:** nginx's `/health` is passed to the backend, so it answers `503` when the database is down and `502` when the backend is, instead of always `200` | — |
| 15 | Container build | **Fixed in Phase 6:** `.dockerignore` keeps `.env` files, uploads, backups, logs, databases and `node_modules` out of the build context | — |
| 16 | Compose variables | **Fixed in Phase 7:** one `x-app-environment` block gives the backend, worker and beat every variable the code reads; `.env.production.example` lists only variables that are used | `docker compose -f docker-compose.prod.yml config` |
| 17 | Token revocation timing | **Fixed in Phase 8:** tokens carry their issue time in microseconds (`iat_us`) and are compared with the revocation time at that precision, so a token issued right after a revocation (password change, reset, log out everywhere), even in the same second, works. Tokens issued before Phase 8 (no `iat_us`) keep the whole-second rule until they expire | — |
---

## 13. Hardening checklist before go-live

| # | Item | How to check |
|---|---|---|
| 1 | All secrets generated fresh for this installation: `SECRET_KEY`, `JWT_SECRET_KEY`, `DB_PASSWORD`, `REDIS_PASSWORD`, `TWO_FACTOR_ENCRYPTION_KEY`, `METRICS_TOKEN`, `MAIL_PASSWORD`; no `CHANGE_ME` left | `grep CHANGE_ME .env` returns nothing; backend starts with `FLASK_ENV=production` |
| 2 | `.env` readable only by the deploy user (`chmod 600 .env`), not in git, stored in a secret manager | `git status` clean; file mode |
| 3 | `TWO_FACTOR_ENCRYPTION_KEY` set before the first 2FA enrolment, and backed up separately | Value present in the secret store |
| 4 | Initial `admin` password changed after first login; personal administrator accounts created; shared `admin` deactivated or kept for break-glass only | `GET /api/v1/users` |
| 5 | 2FA required for Administrator, Financial Manager and any role with `user_admin`, `system_admin` or approval/posting rights | `GET /api/v1/users/roles` shows `require_two_factor: true` |
| 6 | `user_admin`, `user_create` and `system_admin` held only by administrators | Role review |
| 7 | `enforce_segregation_of_duties` on; `journal_approval_threshold` set by policy | Organization settings |
| 8 | Valid TLS certificate in `./nginx/ssl/`, `server_name` set, `FORCE_HTTPS=true`, `JWT_COOKIE_SECURE=true`, `TRUSTED_PROXY_COUNT=1` | `curl -I http://<host>` redirects; `curl -I https://<host>/api/v1/health` shows HSTS |
| 9 | Security headers, including Content-Security-Policy, on every response (gap 1) | `curl -I https://<host>/`; the browser console shows no CSP violation |
| 10 | Only 80 and 443 reachable from outside. Prometheus is bound to `127.0.0.1:9090`; PostgreSQL and Redis stay unpublished (never use the development `docker-compose.yml`, which publishes 5432, 6379 and 5000, in production) | `docker compose ps`; external port scan |
| 11 | Host firewall (for example `ufw` or the cloud security group): allow 443 (and 80 for the redirect) from users, SSH only from administration addresses, deny everything else | Firewall rules |
| 12 | `CORS_ORIGINS` empty (same-origin) or an explicit list; `AUTH_TOKENS_IN_BODY=false` | `.env` |
| 13 | `METRICS_TOKEN` set and Prometheus config file mode `600` (done by `scripts/deploy-production.sh`) | `/metrics` without token answers 401 |
| 14 | Least-privilege database role in use (section 6.4): `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DATABASE_URL` set; the deploy log shows "Granting data access to the application role" | `\du` in `psql`: `ngo_app` is not a superuser; `docker compose exec backend env` shows `ngo_app` in `DATABASE_URL` |
| 15 | `./backups`, `./uploads`, `./logs` mode `700`, owned by the container user | `ls -ld` |
| 16 | `BACKUP_ENCRYPTION_KEY` set, stored in two places off the server, `BACKUP_REQUIRE_ENCRYPTION=true`; off-site, versioned backup copy configured and a restore tested (`RESTORE_DRILL_DATABASE_URL` set for the weekly drill) | [Operations runbook](operations-runbook.md) sections 3.4 and 5 |
| 17 | `ORG_EMAIL` and mail settings configured for the worker so backup and drill alerts arrive | Trigger `tasks.verify_backups` |
| 18 | The CI `audit` job passed on the release commit, and `pip-audit` / `npm audit --omit=dev` were run by hand without exceptions; images pulled fresh | Section 11 |
| 19 | Logs collected centrally (including the `ngo.security` logger) and retained per policy | Log platform |
| 20 | Sentry, if used, points to a project with restricted access | Sentry settings |

---

## 14. Incident response outline

Record every step (who, when, what) in the incident log. The audit log is evidence: export it
(`GET /api/v1/audit/export`) before changing anything, and take a backup (`python database_setup.py backup`)
to freeze the state.

### 14.1 Suspected account compromise

1. **Contain.** Deactivate the account (`PUT /api/v1/users/<id>` with `{"is_active": false}`): all
   sessions and tokens are revoked at once. If the user must keep working, reset the password instead
   (`POST /api/v1/users/<id>/reset-password`), which also revokes everything.
2. **Reset 2FA** if the second factor may be compromised: `POST /api/v1/users/<id>/two-factor/reset`, then
   let the user enroll again (new secret and recovery codes).
3. **Review the audit log** for that user (`GET /api/v1/audit/user-activity/<id>`,
   `GET /api/v1/audit/logs?user_id=<id>`): logins and their IPs, `LOGIN_FAILED`, `2FA_RECOVERY_USED`,
   role or scope changes, approvals, postings, reversals, payments, bank account and supplier changes, new
   users, attachment deletions. Check `GET /api/v1/audit/security-alerts`.
4. **Check the books**: entries posted or approved by the account; reverse unauthorized entries (never
   delete them) and document each reversal.
5. If an administrator account was compromised: review every role and user change, rotate
   `JWT_SECRET_KEY` (signs everyone out) and any secret the account could read, and review backups access.
6. Re-enable the account only after the user has a new password and 2FA.

### 14.2 Data breach (database, backups, logs or server)

1. Isolate the affected host or storage (firewall, revoke cloud credentials); keep it for forensics.
2. Determine what was exposed: database or backups (all financial data, user e-mails, password hashes,
   encrypted 2FA secrets), attachments, logs (IP addresses, user ids).
3. Rotate all secrets (section 6.3): `JWT_SECRET_KEY`, `SECRET_KEY`, `DB_PASSWORD`, `REDIS_PASSWORD`,
   `METRICS_TOKEN`, `MAIL_PASSWORD`. If `TWO_FACTOR_ENCRYPTION_KEY` may be exposed together with the
   database, treat every 2FA secret as compromised: change the key and have every user re-enroll.
4. Force password resets for all users (password hashes may be attacked offline).
5. Rebuild the server from clean images if the host was compromised, restore from a verified backup made
   before the intrusion ([operations runbook](operations-runbook.md), section 4), and compare ledger totals
   with the manifest.
6. Notify management, donors and authorities as required by your contracts and the applicable
   data-protection law.

### 14.3 Lost or stolen backup

1. Identify which backups (dates) and whether the copy was encrypted (the manifest's `encryption` field;
   backups made with `BACKUP_ENCRYPTION_KEY` since Phase 8 are).
2. Unencrypted copy: handle as a data breach (14.2), steps 2 to 6. The backup contains the password
   hashes and the encrypted 2FA secrets; their protection depends on `TWO_FACTOR_ENCRYPTION_KEY` (or
   `SECRET_KEY` when no dedicated key is set) not being stored with it.
3. Encrypted copy: confirm the encryption key was not exposed; rotate it for future backups (operations
   runbook, "Backup encryption key").
4. Review who had access to the backup location and tighten it (section 10).
