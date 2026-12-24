DROP INDEX jobs_finished, messages_unfinished;
DROP FUNCTION app.housekeeping();
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT tablename FROM pg_policies WHERE schemaname = 'public' AND policyname = 'tenant' AND tablename <> 'organizations' LOOP
    EXECUTE format('ALTER POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
  END LOOP;
END $$;
ALTER POLICY readable ON documents USING (read_principals && app.principals());
