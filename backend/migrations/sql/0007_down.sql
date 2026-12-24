DROP FUNCTION app.claim_research(int);
DROP TABLE agent_citations, agent_sections;
DELETE FROM agent_runs;
ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check, DROP COLUMN title, DROP COLUMN language, DROP COLUMN kb_id, DROP COLUMN model, DROP COLUMN stage, DROP COLUMN current,
  DROP COLUMN reviewed, DROP COLUMN attempts, DROP COLUMN lease_until, DROP COLUMN finished_at;
ALTER TABLE agent_runs ADD CHECK (status IN ('running','complete','incomplete','failed','cancelled')), ADD COLUMN conversation_id uuid, ADD COLUMN limits jsonb NOT NULL, ADD COLUMN report_md text,
  ADD FOREIGN KEY (org_id, conversation_id) REFERENCES conversations (org_id, id);
DROP INDEX agent_runs_own, agent_runs_waiting;
CREATE TABLE agent_steps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, run_id uuid NOT NULL, ordinal int NOT NULL, node text NOT NULL,
  status text NOT NULL, input jsonb, output jsonb, error text, duration_ms int, UNIQUE (run_id, ordinal), FOREIGN KEY (org_id, run_id) REFERENCES agent_runs (org_id, id) ON DELETE CASCADE);
ALTER TABLE agent_steps ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON agent_steps USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id());
CREATE POLICY own ON agent_steps AS RESTRICTIVE TO app_api USING (run_id IN (SELECT id FROM agent_runs));
GRANT SELECT, INSERT, UPDATE, DELETE ON agent_steps TO app_api, app_worker;
