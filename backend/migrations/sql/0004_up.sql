ALTER TABLE document_versions ADD COLUMN file_name text NOT NULL DEFAULT '', ADD COLUMN language text, ADD COLUMN passages int,
  ADD COLUMN warnings jsonb NOT NULL DEFAULT '[]', ADD COLUMN created_by uuid;
CREATE INDEX documents_list ON documents (kb_id, created_at DESC, id) WHERE archived_at IS NULL;
CREATE INDEX folders_kb ON folders (kb_id, parent_id);
CREATE UNIQUE INDEX folders_name ON folders (kb_id, parent_id, lower(name)) NULLS NOT DISTINCT;

-- 1 read, 2 write, 3 manage, NULL none
CREATE FUNCTION app.kb_level(k uuid) RETURNS int LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT max(CASE level WHEN 'manage' THEN 3 WHEN 'write' THEN 2 ELSE 1 END) FROM kb_grants
  WHERE org_id = app.org_id() AND kb_id = k AND principal_id = ANY (app.principals()) $$;

-- Restricted documents are changed by their creator and by people with a write grant on the document itself;
-- all others by people who may write to the knowledge base. Always at least an editor who can read the document.
CREATE FUNCTION app.may_write_document(d uuid, k uuid, is_restricted boolean, creator uuid, readers uuid[]) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT app.member_role() IN ('owner', 'admin', 'editor') AND readers && app.principals() AND CASE WHEN is_restricted
    THEN coalesce(creator = app.user_id(), false) OR EXISTS (SELECT 1 FROM document_grants WHERE org_id = app.org_id()
         AND document_id = d AND level = 'write' AND principal_id = ANY (app.principals()))
    ELSE coalesce(app.kb_level(k), 0) >= 2 END $$;
CREATE FUNCTION app.may_write_document(d uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT coalesce((SELECT app.may_write_document(id, kb_id, restricted, created_by, read_principals) FROM documents
                   WHERE id = d AND org_id = app.org_id()), false) $$;
REVOKE ALL ON FUNCTION app.kb_level(uuid), app.may_write_document(uuid, uuid, boolean, uuid, uuid[]), app.may_write_document(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.kb_level(uuid), app.may_write_document(uuid, uuid, boolean, uuid, uuid[]), app.may_write_document(uuid) TO app_api;

DROP POLICY w_ins ON documents; DROP POLICY w_upd ON documents; DROP POLICY w_del ON documents;
CREATE POLICY w_ins ON documents AS RESTRICTIVE FOR INSERT TO app_api
  WITH CHECK ((SELECT app.member_role()) IN ('owner', 'admin', 'editor') AND app.kb_level(kb_id) >= 2);
CREATE POLICY w_upd ON documents AS RESTRICTIVE FOR UPDATE TO app_api USING (app.may_write_document(id, kb_id, restricted, created_by, read_principals));
CREATE POLICY w_del ON documents AS RESTRICTIVE FOR DELETE TO app_api USING (app.may_write_document(id, kb_id, restricted, created_by, read_principals));

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['document_grants', 'document_versions', 'document_tags'] LOOP
    EXECUTE format('DROP POLICY w_ins ON %I; DROP POLICY w_update ON %1$I; DROP POLICY w_delete ON %1$I', t);
    EXECUTE format('CREATE POLICY w_ins ON %I AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK (app.may_write_document(document_id))', t);
    EXECUTE format('CREATE POLICY w_update ON %I AS RESTRICTIVE FOR UPDATE TO app_api USING (app.may_write_document(document_id))', t);
    EXECUTE format('CREATE POLICY w_delete ON %I AS RESTRICTIVE FOR DELETE TO app_api USING (app.may_write_document(document_id))', t);
  END LOOP;
END $$;

-- The existence and name of a knowledge base can be confidential too. Admins see all, to manage access.
CREATE POLICY readable ON knowledge_bases AS RESTRICTIVE FOR SELECT TO app_api
  USING (app.kb_level(id) IS NOT NULL OR (SELECT app.member_role()) IN ('owner', 'admin'));
CREATE POLICY readable ON kb_grants AS RESTRICTIVE FOR SELECT TO app_api
  USING ((SELECT app.member_role()) IN ('owner', 'admin') OR principal_id = ANY (app.principals()) OR app.manages_kb(kb_id));
CREATE POLICY readable ON folders AS RESTRICTIVE FOR SELECT TO app_api USING (app.kb_level(kb_id) IS NOT NULL);
CREATE POLICY w_ins ON folders AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) <> 'viewer' AND app.kb_level(kb_id) >= 2);
CREATE POLICY w_upd ON folders AS RESTRICTIVE FOR UPDATE TO app_api USING ((SELECT app.member_role()) <> 'viewer' AND app.kb_level(kb_id) >= 2);
CREATE POLICY w_del ON folders AS RESTRICTIVE FOR DELETE TO app_api USING ((SELECT app.member_role()) <> 'viewer' AND app.kb_level(kb_id) >= 2);
CREATE POLICY w_ins ON tags AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) <> 'viewer');
REVOKE UPDATE, DELETE ON tags FROM app_api;

-- A document whose worker died for good must not look busy forever
CREATE OR REPLACE FUNCTION app.recover_jobs() RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH late AS (SELECT id FROM jobs WHERE status = 'running' AND lease_until < now() FOR UPDATE SKIP LOCKED),
  moved AS (UPDATE jobs j SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'pending' END,
                   lease_until = NULL, last_error = 'The worker stopped before finishing'
            FROM late WHERE j.id = late.id RETURNING j.status, j.kind, j.org_id, j.payload),
  failed AS (UPDATE document_versions v SET status = 'failed', error = 'internal' FROM moved
             WHERE moved.status = 'dead' AND moved.kind = 'document.process' AND v.org_id = moved.org_id AND v.id = (moved.payload ->> 'version_id')::uuid)
  SELECT count(*)::int FROM moved $$;
