-- backend/scripts/db/least_privilege.sql
-- Least-privilege application role (Phase 7, security guide gap 9).
--
-- The PostgreSQL image makes POSTGRES_USER (ngo_user) a superuser. A superuser
-- ignores every grant and could drop the audit-log trigger, so the running
-- application should connect as a separate role that can only read and write
-- data:
--
--   ngo_user  owner of the tables; runs migrations, backups and restores
--             (DATABASE_OWNER_URL)
--   ngo_app   used by the backend, the Celery worker and beat (DATABASE_URL):
--             no DDL, and the audit log is INSERT and SELECT only
--
-- Run once as ngo_user, with psql's variable for the password so it does not
-- land in the shell history:
--
--   docker compose -f docker-compose.prod.yml exec -T database \
--       psql -U ngo_user -d ngo_accounting_prod -v app_password="$APP_DB_PASSWORD" \
--       -f - < backend/scripts/db/least_privilege.sql
--
-- then grant the privileges (repeated by deploy-production.sh after every
-- upgrade when APP_DB_USER is set):
--
--   python database_setup.py grant-app-role ngo_app
--
-- See docs/security-guide.md, "Least-privilege database role".

\set ON_ERROR_STOP on

SELECT format('CREATE ROLE ngo_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
              :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ngo_app')
\gexec

-- Before PostgreSQL 15 every role may create objects in the public schema
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
