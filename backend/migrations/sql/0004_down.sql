CREATE OR REPLACE FUNCTION app.recover_jobs() RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          WITH late AS (SELECT id FROM jobs WHERE status = 'running' AND lease_until < now() FOR UPDATE SKIP LOCKED),
          moved AS (UPDATE jobs j SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'pending' END,
                           lease_until = NULL, last_error = 'The worker stopped before finishing'
                    FROM late WHERE j.id = late.id RETURNING 1)
          SELECT count(*)::int FROM moved $$;
GRANT UPDATE, DELETE ON tags TO app_api;
DROP POLICY w_ins ON tags; DROP POLICY w_del ON folders; DROP POLICY w_upd ON folders; DROP POLICY w_ins ON folders; DROP POLICY readable ON folders;
DROP POLICY readable ON kb_grants; DROP POLICY readable ON knowledge_bases;
DROP POLICY w_ins ON documents; DROP POLICY w_upd ON documents; DROP POLICY w_del ON documents;
CREATE POLICY w_ins ON documents AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) IN ('owner','admin','editor'));
CREATE POLICY w_upd ON documents AS RESTRICTIVE FOR UPDATE TO app_api USING (read_principals && app.principals() AND (SELECT app.member_role()) IN ('owner','admin','editor'));
CREATE POLICY w_del ON documents AS RESTRICTIVE FOR DELETE TO app_api USING (read_principals && app.principals() AND (SELECT app.member_role()) IN ('owner','admin','editor'));
DO $$ DECLARE t text; c text; BEGIN
  FOREACH t IN ARRAY ARRAY['document_grants','document_versions','document_tags'] LOOP
    EXECUTE format('DROP POLICY w_ins ON %I; DROP POLICY w_update ON %1$I; DROP POLICY w_delete ON %1$I', t);
    EXECUTE format('CREATE POLICY w_ins ON %I AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK (document_id IN (SELECT id FROM documents) AND (SELECT app.member_role()) IN (''owner'',''admin'',''editor''))', t);
    FOREACH c IN ARRAY ARRAY['UPDATE','DELETE'] LOOP
      EXECUTE format('CREATE POLICY w_%s ON %I AS RESTRICTIVE FOR %s TO app_api USING (document_id IN (SELECT id FROM documents) AND (SELECT app.member_role()) IN (''owner'',''admin'',''editor''))', lower(c), t, c);
    END LOOP;
  END LOOP;
END $$;
DROP FUNCTION app.may_write_document(uuid); DROP FUNCTION app.may_write_document(uuid, uuid, boolean, uuid, uuid[]); DROP FUNCTION app.kb_level(uuid);
DROP INDEX folders_name; DROP INDEX folders_kb; DROP INDEX documents_list;
ALTER TABLE document_versions DROP COLUMN created_by, DROP COLUMN warnings, DROP COLUMN passages, DROP COLUMN language, DROP COLUMN file_name;
