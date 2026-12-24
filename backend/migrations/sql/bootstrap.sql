-- Run once per database by an administrator, before the first migration:
--   createdb colophon && psql -d colophon -v owner_password=... -v api_password=... -v worker_password=... -f bootstrap.sql
-- pgvector needs a superuser to install; nothing after this file does.
\set ON_ERROR_STOP on
SELECT format('CREATE ROLE %I LOGIN NOBYPASSRLS', r) FROM unnest(ARRAY['app_owner', 'app_api', 'app_worker']) r
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) \gexec
ALTER ROLE app_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'owner_password';
ALTER ROLE app_api LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'api_password';
ALTER ROLE app_worker LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'worker_password';
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;
SELECT format('ALTER DATABASE %I OWNER TO app_owner', current_database()) \gexec
-- Temporary tables could shadow real ones; nobody but the owner needs them.
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO app_api, app_worker', current_database()) \gexec
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS migrations AUTHORIZATION app_owner;
GRANT USAGE ON SCHEMA migrations TO app_api, app_worker;
-- Must be set for the whole role: PostgreSQL ignores this revoke when it is limited to one schema.
ALTER DEFAULT PRIVILEGES FOR ROLE app_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA migrations GRANT SELECT ON TABLES TO app_api, app_worker;
