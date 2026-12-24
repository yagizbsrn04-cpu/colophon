-- Research: a topic becomes questions, every question becomes a checked section, and the sections become a summary.
DROP TABLE agent_steps;  -- never used: the sections below say what was searched and what was found
ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check, DROP COLUMN conversation_id, DROP COLUMN limits, DROP COLUMN report_md;
ALTER TABLE agent_runs ADD CHECK (status IN ('queued','running','complete','incomplete','failed','cancelled')),
  ADD COLUMN title text NOT NULL, ADD COLUMN language text NOT NULL, ADD COLUMN kb_id uuid, ADD COLUMN model text NOT NULL,
  ADD COLUMN stage text CHECK (stage IN ('planning','searching','writing','checking','reviewing','summarizing')), ADD COLUMN current int,
  ADD COLUMN reviewed boolean NOT NULL DEFAULT false, ADD COLUMN attempts int NOT NULL DEFAULT 0, ADD COLUMN lease_until timestamptz, ADD COLUMN finished_at timestamptz,
  ADD FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE SET NULL (kb_id);
CREATE INDEX agent_runs_own ON agent_runs (org_id, user_id, created_at DESC);
CREATE INDEX agent_runs_waiting ON agent_runs (created_at) WHERE status IN ('queued', 'running');
-- Section 0 is the summary
CREATE TABLE agent_sections (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, run_id uuid NOT NULL, ordinal int NOT NULL CHECK (ordinal >= 0), question text NOT NULL,
  follow_up boolean NOT NULL DEFAULT false, status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','missing')), content text NOT NULL DEFAULT '',
  searches text[] NOT NULL DEFAULT '{}', passages int NOT NULL DEFAULT 0, UNIQUE (org_id, id), UNIQUE (run_id, ordinal), FOREIGN KEY (org_id, run_id) REFERENCES agent_runs (org_id, id) ON DELETE CASCADE);
CREATE TABLE agent_citations (org_id uuid NOT NULL, section_id uuid NOT NULL, marker int NOT NULL, document_id uuid NOT NULL, chunk_id uuid, quote text NOT NULL,
  verdict text NOT NULL CHECK (verdict IN ('supported','partial','unsupported','unchecked')), score real, claim_start int NOT NULL, claim_end int NOT NULL,
  ordinal int, page_from int, page_to int, CHECK (claim_start >= 0 AND claim_end > claim_start), PRIMARY KEY (section_id, marker),
  FOREIGN KEY (org_id, section_id) REFERENCES agent_sections (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON agent_citations (document_id);
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['agent_sections','agent_citations'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_api', t);
  END LOOP;
END $$;
CREATE POLICY own ON agent_sections AS RESTRICTIVE TO app_api USING (run_id IN (SELECT id FROM agent_runs));
CREATE POLICY own ON agent_citations AS RESTRICTIVE TO app_api USING (section_id IN (SELECT id FROM agent_sections));
CREATE POLICY readable ON agent_citations AS RESTRICTIVE FOR SELECT TO app_api USING (document_id IN (SELECT id FROM documents));
-- Research runs in the API process, because only that role is held to what the person may read. This function says whose turn it is,
-- nothing more; the run itself is then read with the rights of its owner.
CREATE FUNCTION app.claim_research(lease_seconds int) RETURNS TABLE (id uuid, org_id uuid, user_id uuid, attempts int)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  UPDATE agent_runs SET status = 'failed', stop_reason = 'internal', stage = NULL, lease_until = NULL, finished_at = now()
    WHERE status = 'running' AND lease_until < now() AND attempts >= 5;
  UPDATE agent_runs r SET status = 'running', attempts = r.attempts + 1, lease_until = now() + make_interval(secs => lease_seconds)
  WHERE r.id = (SELECT n.id FROM agent_runs n WHERE n.status = 'queued' OR (n.status = 'running' AND n.lease_until < now())
                ORDER BY n.created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING r.id, r.org_id, r.user_id, r.attempts $$;
REVOKE ALL ON FUNCTION app.claim_research(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.claim_research(int) TO app_api;
