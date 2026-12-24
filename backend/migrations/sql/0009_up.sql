-- Connections to other services. A secret can be written by the API but read only by the worker.
DROP TABLE connectors;  -- never used
CREATE TABLE connector_apps (org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, provider text NOT NULL CHECK (provider IN ('google_drive')), client_id text NOT NULL, secret_ciphertext bytea NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (org_id, provider));
CREATE TABLE connectors (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, user_id uuid NOT NULL, provider text NOT NULL, folder_id text NOT NULL, folder_name text, account text, kb_id uuid,
  status text NOT NULL CHECK (status IN ('waiting','connecting','active','reconnect','failed','removing')), error text,
  state_hash bytea, state_until timestamptz, verifier_ciphertext bytea, code_ciphertext bytea, token_ciphertext bytea,
  cursor text, listed_at timestamptz, last_synced_at timestamptz, next_sync_at timestamptz, job_id uuid, files int NOT NULL DEFAULT 0, problems int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), FOREIGN KEY (org_id, provider) REFERENCES connector_apps (org_id, provider) ON DELETE CASCADE,
  FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE SET NULL (kb_id));
CREATE UNIQUE INDEX ON connectors (state_hash);
CREATE INDEX ON connectors (next_sync_at) WHERE status = 'active';
-- What was found there. Names of files can be confidential, so only the person who connected the account sees them.
CREATE TABLE connector_items (org_id uuid NOT NULL, connector_id uuid NOT NULL, external_id text NOT NULL, folder boolean NOT NULL DEFAULT false, name text NOT NULL, document_id uuid,
  content text, access text, status text NOT NULL CHECK (status IN ('folder','synced','skipped','failed')), reason text, PRIMARY KEY (connector_id, external_id),
  FOREIGN KEY (org_id, connector_id) REFERENCES connectors (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE SET NULL (document_id));
CREATE INDEX ON connector_items (document_id);
DO $$ DECLARE t text; cols text; BEGIN
  FOREACH t IN ARRAY ARRAY['connector_apps','connectors','connector_items'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_worker', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['connector_apps','connectors'] LOOP
    SELECT string_agg(quote_ident(column_name), ', ') INTO cols FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = t AND column_name !~ '(_hash|_ciphertext)$';
    EXECUTE format('GRANT SELECT (%s), INSERT, UPDATE, DELETE ON %I TO app_api', cols, t);
    EXECUTE format('CREATE POLICY admins ON %I AS RESTRICTIVE TO app_api USING ((SELECT app.member_role()) IN (''owner'', ''admin''))', t);
  END LOOP;
END $$;
GRANT SELECT ON connector_items TO app_api;
CREATE POLICY own ON connector_items AS RESTRICTIVE TO app_api USING (connector_id IN (SELECT id FROM connectors WHERE user_id = app.user_id()));
-- The way back from the other service: the one-time value must be known, fresh, and used by the person who started
CREATE FUNCTION app.finish_connection(p_state bytea, p_code bytea) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  UPDATE connectors SET status = 'connecting', code_ciphertext = p_code, state_hash = NULL, state_until = NULL, error = NULL
  WHERE org_id = app.org_id() AND user_id = app.user_id() AND state_hash = p_state AND state_until > now() AND app.member_role() IN ('owner', 'admin') RETURNING id $$;
-- For shared files the worker needs to know which members an address belongs to, and nothing else about them
CREATE FUNCTION app.members_by_address(addresses text[], domains text[]) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT m.user_id FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.org_id = app.org_id()
    AND (lower(u.email::text) = ANY (addresses) OR split_part(lower(u.email::text), '@', 2) = ANY (domains)) $$;
CREATE FUNCTION app.enqueue_syncs() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH due AS (UPDATE connectors SET next_sync_at = now() + interval '15 minutes' WHERE status = 'active' AND next_sync_at <= now() RETURNING id, org_id),
  added AS (INSERT INTO jobs (org_id, kind, idempotency_key, payload)
    SELECT org_id, 'connector.sync', id || ':' || extract(epoch FROM now())::bigint, jsonb_build_object('connector_id', id) FROM due ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*)::int FROM added $$;
-- For the administration page: totals only, and new tries for work that was given up
CREATE FUNCTION app.usage() RETURNS TABLE (documents bigint, bytes bigint, passages bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT (SELECT count(*) FROM documents WHERE org_id = app.org_id()), (SELECT coalesce(sum(byte_size), 0)::bigint FROM document_versions WHERE org_id = app.org_id()),
    (SELECT count(*) FROM chunks WHERE org_id = app.org_id()) WHERE app.member_role() IN ('owner', 'admin') $$;
CREATE FUNCTION app.retry_jobs() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH again AS (UPDATE jobs SET status = 'pending', attempts = 0, run_after = now(), last_error = NULL
    WHERE org_id = app.org_id() AND status = 'dead' AND app.member_role() IN ('owner', 'admin') RETURNING kind, payload),
  versions AS (UPDATE document_versions v SET status = 'queued', error = NULL FROM again
    WHERE again.kind = 'document.process' AND v.org_id = app.org_id() AND v.id = (again.payload ->> 'version_id')::uuid)
  SELECT count(*)::int FROM again $$;
REVOKE ALL ON FUNCTION app.finish_connection(bytea, bytea), app.members_by_address(text[], text[]), app.enqueue_syncs(), app.usage(), app.retry_jobs() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.finish_connection(bytea, bytea), app.usage(), app.retry_jobs() TO app_api;
GRANT EXECUTE ON FUNCTION app.members_by_address(text[], text[]), app.enqueue_syncs() TO app_worker;
