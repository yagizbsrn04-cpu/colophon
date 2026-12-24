-- Figures for the home screen, and quality measured with questions of one's own.
-- What an answer was like, without its text, so that the figures of an organization do not reveal anybody's questions
ALTER TABLE query_events DROP COLUMN config_id, ADD COLUMN found boolean, ADD COLUMN claims int, ADD COLUMN supported int;
DROP TABLE eval_results, eval_runs, eval_cases, eval_datasets, retrieval_configs;  -- never used
-- Questions and results belong to the person who measures: they contain text from documents that person may read.
-- kind: 'answer' has an expected answer; 'none' is a question the documents do not answer
CREATE TABLE eval_cases (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid NOT NULL, kind text NOT NULL CHECK (kind IN ('answer','none')),
  question text NOT NULL, expected text NOT NULL DEFAULT '', generated_by uuid, document_id uuid, passage text, page_from int, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE (org_id, id),
  CHECK ((kind = 'answer') = (expected <> '')), FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON eval_cases (org_id, user_id);
CREATE INDEX ON eval_cases (document_id);
CREATE TABLE eval_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid NOT NULL, kind text NOT NULL CHECK (kind IN ('questions','measure')),
  status text NOT NULL CHECK (status IN ('queued','running','complete','failed','cancelled')), stage text, current int, total int NOT NULL, language text NOT NULL, model text NOT NULL, search_model text NOT NULL, version text NOT NULL,
  figures jsonb, stop_reason text, attempts int NOT NULL DEFAULT 0, lease_until timestamptz, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, UNIQUE (org_id, id));
CREATE INDEX eval_runs_own ON eval_runs (org_id, user_id, created_at DESC);
CREATE INDEX eval_runs_waiting ON eval_runs (created_at) WHERE status IN ('queued', 'running');
-- place: position of the right passage among those the model was given; empty if it was not there
CREATE TABLE eval_results (org_id uuid NOT NULL, run_id uuid NOT NULL, case_id uuid NOT NULL, place int, answer text NOT NULL, found boolean NOT NULL,
  verdict text CHECK (verdict IN ('correct','partial','wrong')), claims int NOT NULL, supported int NOT NULL, latency_ms int NOT NULL, PRIMARY KEY (run_id, case_id),
  FOREIGN KEY (org_id, run_id) REFERENCES eval_runs (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, case_id) REFERENCES eval_cases (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON eval_results (case_id);
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['eval_cases','eval_runs','eval_results'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_api', t);
  END LOOP;
END $$;
CREATE POLICY own ON eval_cases AS RESTRICTIVE TO app_api USING (user_id = app.user_id());
CREATE POLICY readable ON eval_cases AS RESTRICTIVE TO app_api USING (document_id IS NULL OR document_id IN (SELECT id FROM documents));
CREATE POLICY own ON eval_runs AS RESTRICTIVE TO app_api USING (user_id = app.user_id());
CREATE POLICY own ON eval_results AS RESTRICTIVE TO app_api USING (run_id IN (SELECT id FROM eval_runs) AND case_id IN (SELECT id FROM eval_cases));
CREATE FUNCTION app.claim_evaluation(lease_seconds int) RETURNS TABLE (id uuid, org_id uuid, user_id uuid, attempts int)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  UPDATE eval_runs SET status = 'failed', stop_reason = 'internal', stage = NULL, lease_until = NULL, finished_at = now()
    WHERE status = 'running' AND lease_until < now() AND attempts >= 5;
  UPDATE eval_runs r SET status = 'running', attempts = r.attempts + 1, lease_until = now() + make_interval(secs => lease_seconds)
  WHERE r.id = (SELECT n.id FROM eval_runs n WHERE n.status = 'queued' OR (n.status = 'running' AND n.lease_until < now())
                ORDER BY n.created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING r.id, r.org_id, r.user_id, r.attempts $$;
REVOKE ALL ON FUNCTION app.claim_evaluation(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.claim_evaluation(int) TO app_api;
