DROP FUNCTION app.finish_connection(bytea, bytea), app.members_by_address(text[], text[]), app.enqueue_syncs(), app.usage(), app.retry_jobs();
DROP TABLE connector_items, connectors, connector_apps;
CREATE TABLE connectors (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kb_id uuid NOT NULL, provider text NOT NULL, status text NOT NULL, secret_ciphertext bytea, cursor jsonb, last_synced_at timestamptz, last_error text,
  FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE CASCADE);
ALTER TABLE connectors ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON connectors USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id());
CREATE POLICY w_ins ON connectors AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) IN ('owner', 'admin'));
CREATE POLICY w_update ON connectors AS RESTRICTIVE FOR UPDATE TO app_api USING ((SELECT app.member_role()) IN ('owner', 'admin'));
CREATE POLICY w_delete ON connectors AS RESTRICTIVE FOR DELETE TO app_api USING ((SELECT app.member_role()) IN ('owner', 'admin'));
GRANT SELECT (id, org_id, kb_id, provider, status, cursor, last_synced_at, last_error), INSERT, UPDATE, DELETE ON connectors TO app_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON connectors TO app_worker;
