DROP FUNCTION app.claim_evaluation(int);
DROP TABLE eval_results, eval_runs, eval_cases;
ALTER TABLE query_events DROP COLUMN found, DROP COLUMN claims, DROP COLUMN supported, ADD COLUMN config_id uuid;
CREATE TABLE retrieval_configs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, name text NOT NULL, params jsonb NOT NULL, UNIQUE (org_id, id));
CREATE TABLE eval_datasets (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, name text NOT NULL, version int NOT NULL, sha256 bytea NOT NULL, UNIQUE (org_id, id), UNIQUE (org_id, name, version));
CREATE TABLE eval_cases (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, dataset_id uuid NOT NULL, question text NOT NULL, relevant jsonb NOT NULL, reference_answer text,
  UNIQUE (org_id, id), FOREIGN KEY (org_id, dataset_id) REFERENCES eval_datasets (org_id, id) ON DELETE CASCADE);
CREATE TABLE eval_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, dataset_id uuid NOT NULL, config_id uuid NOT NULL, git_sha text NOT NULL, judge_model text, status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), FOREIGN KEY (org_id, dataset_id) REFERENCES eval_datasets (org_id, id), FOREIGN KEY (org_id, config_id) REFERENCES retrieval_configs (org_id, id));
CREATE TABLE eval_results (org_id uuid NOT NULL, run_id uuid NOT NULL, case_id uuid NOT NULL, metrics jsonb NOT NULL, retrieved jsonb NOT NULL, latency_ms int NOT NULL, error text,
  PRIMARY KEY (run_id, case_id), FOREIGN KEY (org_id, run_id) REFERENCES eval_runs (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, case_id) REFERENCES eval_cases (org_id, id));
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['retrieval_configs','eval_datasets','eval_cases','eval_runs','eval_results'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_api, app_worker', t);
  END LOOP;
END $$;
