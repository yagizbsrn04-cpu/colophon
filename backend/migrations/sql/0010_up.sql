-- Cleaning up: what nobody can use any more does not stay. The audit log is never touched.
CREATE FUNCTION app.housekeeping() RETURNS TABLE (what text, removed bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE n bigint; BEGIN
  DELETE FROM sessions WHERE expires_at < now() - interval '30 days' OR revoked_at < now() - interval '30 days';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'sessions'; removed := n; RETURN NEXT;
  DELETE FROM invitations WHERE accepted_at IS NULL AND expires_at < now() - interval '30 days';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'invitations'; removed := n; RETURN NEXT;
  DELETE FROM jobs WHERE status = 'succeeded' AND created_at < now() - interval '14 days';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'jobs'; removed := n; RETURN NEXT;
  DELETE FROM connectors WHERE status = 'waiting' AND kb_id IS NULL AND state_until < now() - interval '1 day';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'connection attempts'; removed := n; RETURN NEXT;
  DELETE FROM query_events WHERE created_at < now() - interval '400 days';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'query events'; removed := n; RETURN NEXT;
  DELETE FROM llm_calls WHERE created_at < now() - interval '400 days';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'model calls'; removed := n; RETURN NEXT;
  -- An answer whose process ended in the middle must not look as if it were still being written
  UPDATE messages SET status = 'stopped' WHERE status = 'streaming' AND created_at < now() - interval '1 hour';
  GET DIAGNOSTICS n = ROW_COUNT; what := 'unfinished answers'; removed := n; RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION app.housekeeping() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.housekeeping() TO app_worker;
CREATE INDEX jobs_finished ON jobs (created_at) WHERE status = 'succeeded';
CREATE INDEX messages_unfinished ON messages (created_at) WHERE status = 'streaming';
-- The same rules, asked once per statement instead of once per row
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT tablename FROM pg_policies WHERE schemaname = 'public' AND policyname = 'tenant' AND tablename <> 'organizations' LOOP
    EXECUTE format('ALTER POLICY tenant ON %I USING (org_id = (SELECT app.org_id())) WITH CHECK (org_id = (SELECT app.org_id()))', t);
  END LOOP;
END $$;
ALTER POLICY readable ON documents USING (read_principals && (SELECT app.principals()));
