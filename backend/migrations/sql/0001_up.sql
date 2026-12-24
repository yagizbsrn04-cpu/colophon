-- Baseline schema. Never edit after the first deployment; add a migration instead.
-- Needs bootstrap.sql first: it creates the roles and extensions.
-- Every tenant table carries org_id, has row-level security enabled, and uses composite foreign keys
-- (org_id, x_id), because foreign-key checks bypass row-level security. Tables belong to a migration role that
-- the application never uses to connect; owners bypass row-level security.
CREATE SCHEMA app;

-- Request context, set per transaction with SET LOCAL. Unset context matches no rows.
CREATE FUNCTION app.org_id() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.org_id', true), '')::uuid $$;
CREATE FUNCTION app.user_id() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
CREATE FUNCTION app.principals() RETURNS uuid[] LANGUAGE sql STABLE AS
$$ SELECT coalesce(nullif(current_setting('app.principals', true), '')::uuid[], '{}') $$;

-- ===== Identity =====
CREATE TABLE plans (id text PRIMARY KEY, name text NOT NULL, limits jsonb NOT NULL);
CREATE TABLE organizations (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL, slug citext NOT NULL UNIQUE,
  is_demo boolean NOT NULL DEFAULT false, settings jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email citext NOT NULL UNIQUE, name text NOT NULL,
  password_hash text NOT NULL, email_verified_at timestamptz, disabled_at timestamptz, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE sessions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  token_hash bytea NOT NULL UNIQUE, ip inet, user_agent text, expires_at timestamptz NOT NULL, revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE memberships (org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('owner','admin','editor','viewer')), created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (org_id, user_id));
CREATE INDEX ON memberships (user_id);
CREATE TABLE teams (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
  name text NOT NULL, UNIQUE (org_id, id), UNIQUE (org_id, name));
CREATE TABLE team_members (org_id uuid NOT NULL, team_id uuid NOT NULL, user_id uuid NOT NULL, PRIMARY KEY (team_id, user_id),
  FOREIGN KEY (org_id, team_id) REFERENCES teams (org_id, id) ON DELETE CASCADE,
  FOREIGN KEY (org_id, user_id) REFERENCES memberships (org_id, user_id) ON DELETE CASCADE);
CREATE TABLE invitations (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
  email citext NOT NULL, role text NOT NULL CHECK (role IN ('admin','editor','viewer')), token_hash bytea NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL, accepted_at timestamptz);
CREATE TABLE api_keys (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, user_id uuid NOT NULL, name text NOT NULL,
  prefix text NOT NULL, key_hash bytea NOT NULL UNIQUE, scopes text[] NOT NULL, last_used_at timestamptz, expires_at timestamptz, revoked_at timestamptz,
  FOREIGN KEY (org_id, user_id) REFERENCES memberships (org_id, user_id) ON DELETE CASCADE);

-- ===== Knowledge =====
CREATE TABLE workspaces (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
  name text NOT NULL, UNIQUE (org_id, id));
CREATE TABLE knowledge_bases (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, workspace_id uuid NOT NULL, name text NOT NULL,
  description text, is_demo boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id),
  FOREIGN KEY (org_id, workspace_id) REFERENCES workspaces (org_id, id) ON DELETE CASCADE);
-- principal_id is a user id, a team id, or the organization id (everyone in the organization)
CREATE TABLE kb_grants (org_id uuid NOT NULL, kb_id uuid NOT NULL, principal_id uuid NOT NULL, level text NOT NULL CHECK (level IN ('read','write','manage')),
  PRIMARY KEY (kb_id, principal_id), FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE CASCADE);
CREATE TABLE folders (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kb_id uuid NOT NULL, parent_id uuid, name text NOT NULL,
  UNIQUE (org_id, id), FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE CASCADE,
  FOREIGN KEY (org_id, parent_id) REFERENCES folders (org_id, id) ON DELETE CASCADE);
CREATE TABLE documents (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kb_id uuid NOT NULL, folder_id uuid, title text NOT NULL,
  source text NOT NULL DEFAULT 'upload', external_id text, restricted boolean NOT NULL DEFAULT false,
  read_principals uuid[] NOT NULL DEFAULT '{}',  -- derived from grants by app.refresh_readers; never written by hand
  metadata jsonb NOT NULL DEFAULT '{}', current_version_id uuid, created_by uuid, archived_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, id), FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE CASCADE,
  FOREIGN KEY (org_id, folder_id) REFERENCES folders (org_id, id));
CREATE INDEX ON documents (org_id, kb_id); CREATE INDEX ON documents USING gin (read_principals); CREATE INDEX ON documents USING gin (metadata jsonb_path_ops);
CREATE UNIQUE INDEX ON documents (org_id, source, external_id) WHERE external_id IS NOT NULL;
CREATE TABLE document_grants (org_id uuid NOT NULL, document_id uuid NOT NULL, principal_id uuid NOT NULL, level text NOT NULL CHECK (level IN ('read','write')),
  PRIMARY KEY (document_id, principal_id), FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
CREATE TABLE document_versions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, document_id uuid NOT NULL, version int NOT NULL,
  storage_key text NOT NULL, sha256 bytea NOT NULL, mime_type text NOT NULL, byte_size bigint NOT NULL, page_count int,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','parsing','chunking','embedding','ready','failed')), error text,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), UNIQUE (document_id, version),
  FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
ALTER TABLE documents ADD FOREIGN KEY (org_id, current_version_id) REFERENCES document_versions (org_id, id) DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE tags (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, name citext NOT NULL,
  UNIQUE (org_id, id), UNIQUE (org_id, name));
CREATE TABLE document_tags (org_id uuid NOT NULL, document_id uuid NOT NULL, tag_id uuid NOT NULL, PRIMARY KEY (document_id, tag_id),
  FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, tag_id) REFERENCES tags (org_id, id) ON DELETE CASCADE);

-- ===== Search index =====
CREATE TABLE embedding_models (id smallint PRIMARY KEY, name text NOT NULL, revision text NOT NULL, dimensions int NOT NULL, UNIQUE (name, revision));
CREATE TABLE chunks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kb_id uuid NOT NULL, document_id uuid NOT NULL, version_id uuid NOT NULL,
  ordinal int NOT NULL, heading_path text[] NOT NULL DEFAULT '{}', page_from int, page_to int, char_start int NOT NULL, char_end int NOT NULL,
  content text NOT NULL, term_count int NOT NULL, UNIQUE (org_id, id), UNIQUE (version_id, ordinal),
  FOREIGN KEY (org_id, version_id) REFERENCES document_versions (org_id, id) ON DELETE CASCADE,
  FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON chunks (org_id, kb_id); CREATE INDEX ON chunks (document_id);
CREATE TABLE chunk_embeddings (org_id uuid NOT NULL, kb_id uuid NOT NULL, document_id uuid NOT NULL, chunk_id uuid NOT NULL,
  model_id smallint NOT NULL REFERENCES embedding_models, embedding vector NOT NULL, PRIMARY KEY (chunk_id, model_id),
  FOREIGN KEY (org_id, chunk_id) REFERENCES chunks (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON chunk_embeddings (document_id);
CREATE TABLE chunk_terms (org_id uuid NOT NULL, kb_id uuid NOT NULL, document_id uuid NOT NULL, chunk_id uuid NOT NULL, term text NOT NULL, tf int NOT NULL,
  PRIMARY KEY (kb_id, term, chunk_id) INCLUDE (tf, document_id, org_id), FOREIGN KEY (org_id, chunk_id) REFERENCES chunks (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON chunk_terms (chunk_id);
CREATE TABLE jobs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, kind text NOT NULL,
  idempotency_key text NOT NULL, payload jsonb NOT NULL, status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','dispatched','running','succeeded','failed','dead')),
  attempts int NOT NULL DEFAULT 0, last_error text, run_after timestamptz NOT NULL DEFAULT now(),
  lease_until timestamptz,  -- renewed by the running worker; an expired lease means the worker died
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, kind, idempotency_key));
CREATE INDEX ON jobs (run_after) WHERE status = 'pending';
CREATE INDEX ON jobs (lease_until) WHERE status = 'running';

-- ===== Workspace, agent, document intelligence =====
CREATE TABLE conversations (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, workspace_id uuid NOT NULL, user_id uuid NOT NULL, title text NOT NULL,
  pinned boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id),
  FOREIGN KEY (org_id, workspace_id) REFERENCES workspaces (org_id, id) ON DELETE CASCADE);
CREATE TABLE messages (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, conversation_id uuid NOT NULL, role text NOT NULL CHECK (role IN ('user','assistant')),
  content text NOT NULL, status text NOT NULL CHECK (status IN ('streaming','complete','stopped','failed')), saved boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), FOREIGN KEY (org_id, conversation_id) REFERENCES conversations (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON messages (conversation_id, created_at);
CREATE TABLE message_citations (org_id uuid NOT NULL, message_id uuid NOT NULL, marker int NOT NULL, document_id uuid NOT NULL, chunk_id uuid, quote text NOT NULL,
  verdict text NOT NULL CHECK (verdict IN ('supported','partial','unsupported','unchecked')), score real, PRIMARY KEY (message_id, marker),
  FOREIGN KEY (org_id, message_id) REFERENCES messages (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);
CREATE TABLE feedback (org_id uuid NOT NULL, message_id uuid NOT NULL, user_id uuid NOT NULL, rating smallint NOT NULL CHECK (rating IN (-1, 1)), comment text,
  created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (message_id, user_id), FOREIGN KEY (org_id, message_id) REFERENCES messages (org_id, id) ON DELETE CASCADE);
CREATE TABLE agent_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, conversation_id uuid, user_id uuid NOT NULL, question text NOT NULL,
  status text NOT NULL CHECK (status IN ('running','complete','incomplete','failed','cancelled')), limits jsonb NOT NULL, report_md text, stop_reason text,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), FOREIGN KEY (org_id, conversation_id) REFERENCES conversations (org_id, id));
CREATE TABLE agent_steps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, run_id uuid NOT NULL, ordinal int NOT NULL, node text NOT NULL,
  status text NOT NULL, input jsonb, output jsonb, error text, duration_ms int, UNIQUE (run_id, ordinal), FOREIGN KEY (org_id, run_id) REFERENCES agent_runs (org_id, id) ON DELETE CASCADE);
CREATE TABLE extractions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, document_id uuid NOT NULL, version_id uuid NOT NULL, chunk_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('summary','key_info','date','entity','financial','risk','obligation','decision','action_item')), value jsonb NOT NULL, quote text NOT NULL,
  confidence real, FOREIGN KEY (org_id, document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, chunk_id) REFERENCES chunks (org_id, id) ON DELETE CASCADE);
CREATE INDEX ON extractions (document_id, kind);
CREATE TABLE document_relations (org_id uuid NOT NULL, from_document_id uuid NOT NULL, to_document_id uuid NOT NULL, kind text NOT NULL, evidence jsonb NOT NULL,
  PRIMARY KEY (from_document_id, to_document_id, kind), FOREIGN KEY (org_id, from_document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE,
  FOREIGN KEY (org_id, to_document_id) REFERENCES documents (org_id, id) ON DELETE CASCADE);

-- ===== Evaluation =====
CREATE TABLE retrieval_configs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, name text NOT NULL, params jsonb NOT NULL, UNIQUE (org_id, id));
CREATE TABLE eval_datasets (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, name text NOT NULL, version int NOT NULL, sha256 bytea NOT NULL, UNIQUE (org_id, id), UNIQUE (org_id, name, version));
CREATE TABLE eval_cases (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, dataset_id uuid NOT NULL, question text NOT NULL, relevant jsonb NOT NULL, reference_answer text,
  UNIQUE (org_id, id), FOREIGN KEY (org_id, dataset_id) REFERENCES eval_datasets (org_id, id) ON DELETE CASCADE);
CREATE TABLE eval_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, dataset_id uuid NOT NULL, config_id uuid NOT NULL, git_sha text NOT NULL, judge_model text, status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (org_id, id), FOREIGN KEY (org_id, dataset_id) REFERENCES eval_datasets (org_id, id), FOREIGN KEY (org_id, config_id) REFERENCES retrieval_configs (org_id, id));
CREATE TABLE eval_results (org_id uuid NOT NULL, run_id uuid NOT NULL, case_id uuid NOT NULL, metrics jsonb NOT NULL, retrieved jsonb NOT NULL, latency_ms int NOT NULL, error text,
  PRIMARY KEY (run_id, case_id), FOREIGN KEY (org_id, run_id) REFERENCES eval_runs (org_id, id) ON DELETE CASCADE, FOREIGN KEY (org_id, case_id) REFERENCES eval_cases (org_id, id));

-- ===== Operations and administration =====
CREATE TABLE query_events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid, kind text NOT NULL, config_id uuid, stage_ms jsonb NOT NULL, result_count int, error text, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON query_events (org_id, created_at);
CREATE TABLE llm_calls (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid, purpose text NOT NULL, provider text NOT NULL, model text NOT NULL,
  input_tokens int, output_tokens int, cost_usd numeric(12,6), latency_ms int NOT NULL, error text, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON llm_calls (org_id, created_at);
CREATE TABLE model_configs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, provider text NOT NULL, model text NOT NULL, purpose text NOT NULL, secret_ciphertext bytea, enabled boolean NOT NULL DEFAULT true);
CREATE TABLE subscriptions (org_id uuid PRIMARY KEY REFERENCES organizations ON DELETE CASCADE, plan_id text NOT NULL REFERENCES plans, status text NOT NULL, billing_provider text, external_id text, period_end timestamptz);
CREATE TABLE connectors (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kb_id uuid NOT NULL, provider text NOT NULL, status text NOT NULL, secret_ciphertext bytea, cursor jsonb, last_synced_at timestamptz, last_error text,
  FOREIGN KEY (org_id, kb_id) REFERENCES knowledge_bases (org_id, id) ON DELETE CASCADE);
CREATE TABLE notifications (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE, user_id uuid NOT NULL, kind text NOT NULL, body jsonb NOT NULL, read_at timestamptz, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE audit_log (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id uuid NOT NULL, actor_id uuid, action text NOT NULL, target_type text, target_id uuid, detail jsonb NOT NULL DEFAULT '{}', ip inet, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON audit_log (org_id, created_at);

-- ===== Derived readers: restricted documents use their own grants, all others inherit the knowledge base =====
CREATE FUNCTION app.readers(d_org uuid, d_kb uuid, d_id uuid, d_restricted boolean) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT p), '{}') FROM (
    SELECT principal_id p FROM document_grants WHERE org_id = d_org AND document_id = d_id
    UNION ALL SELECT principal_id FROM kb_grants WHERE org_id = d_org AND kb_id = d_kb AND NOT d_restricted) s $$;
-- pg_temp stands last in every search_path: first is its default, and a temporary table could then shadow a real one.
-- Role and grant lookups come from the tables, not from request context, so the application cannot assert them.
CREATE FUNCTION app.member_role() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS
$$ SELECT role FROM memberships WHERE org_id = app.org_id() AND user_id = app.user_id() $$;
CREATE FUNCTION app.manages_kb(k uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS
$$ SELECT EXISTS (SELECT 1 FROM kb_grants WHERE org_id = app.org_id() AND kb_id = k AND level = 'manage' AND principal_id = ANY (app.principals())) $$;
CREATE FUNCTION app.on_document() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN
  NEW.read_principals := app.readers(NEW.org_id, NEW.kb_id, NEW.id, NEW.restricted)
    || CASE WHEN NEW.created_by IS NULL THEN '{}'::uuid[] ELSE ARRAY[NEW.created_by] END; RETURN NEW; END $$;
CREATE TRIGGER documents_readers BEFORE INSERT OR UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION app.on_document();
CREATE FUNCTION app.on_document_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN
  UPDATE documents SET restricted = restricted WHERE id = coalesce(NEW.document_id, OLD.document_id); RETURN NULL; END $$;
CREATE TRIGGER grants_readers AFTER INSERT OR UPDATE OR DELETE ON document_grants FOR EACH ROW EXECUTE FUNCTION app.on_document_grant();
CREATE FUNCTION app.on_kb_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN
  UPDATE documents SET restricted = restricted WHERE kb_id = coalesce(NEW.kb_id, OLD.kb_id); RETURN NULL; END $$;
CREATE TRIGGER kb_grants_readers AFTER INSERT OR UPDATE OR DELETE ON kb_grants FOR EACH ROW EXECUTE FUNCTION app.on_kb_grant();

-- ===== Roles and row-level security =====
GRANT USAGE ON SCHEMA public, app TO app_api, app_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_api, app_worker;
REVOKE UPDATE, DELETE ON audit_log FROM app_api, app_worker;
REVOKE ALL ON users, sessions FROM app_worker;
REVOKE INSERT, UPDATE, DELETE ON plans, embedding_models FROM app_api, app_worker;
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.table_name FROM information_schema.columns c JOIN information_schema.tables b USING (table_schema, table_name)
           WHERE c.table_schema = 'public' AND c.column_name = 'org_id' AND b.table_type = 'BASE TABLE' LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app.org_id()) WITH CHECK (org_id = app.org_id())', t);
  END LOOP;
  -- Document permission, inherited by everything derived from a document. Applies to the API role only;
  -- the worker indexes documents nobody has opened yet and is confined to one tenant per job.
  EXECUTE 'CREATE POLICY readable ON documents AS RESTRICTIVE FOR SELECT TO app_api USING (read_principals && app.principals())';
  FOREACH t IN ARRAY ARRAY['document_versions','document_tags','chunks','chunk_embeddings','chunk_terms','message_citations','extractions'] LOOP
    EXECUTE format('CREATE POLICY readable ON %I AS RESTRICTIVE FOR SELECT TO app_api USING (document_id IN (SELECT id FROM documents))', t);
  END LOOP;
END $$;
CREATE POLICY readable ON document_relations AS RESTRICTIVE FOR SELECT TO app_api
  USING (from_document_id IN (SELECT id FROM documents) AND to_document_id IN (SELECT id FROM documents));
ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON organizations USING (id = app.org_id() OR id IN (SELECT org_id FROM memberships WHERE user_id = app.user_id()));
CREATE POLICY own_memberships ON memberships FOR SELECT USING (user_id = app.user_id());
ALTER TABLE users ENABLE ROW LEVEL SECURITY; ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;
CREATE POLICY visible ON users FOR SELECT USING (id = app.user_id() OR id IN (SELECT user_id FROM memberships WHERE org_id = app.org_id()));
CREATE POLICY own ON users FOR UPDATE USING (id = app.user_id());
CREATE POLICY own ON sessions USING (user_id = app.user_id());
CREATE POLICY own ON conversations AS RESTRICTIVE USING (user_id = app.user_id());
CREATE POLICY own ON messages AS RESTRICTIVE USING (conversation_id IN (SELECT id FROM conversations));
-- Writes. A SELECT policy does not restrict an UPDATE or DELETE that has no WHERE clause, so writes need their own rules.
CREATE POLICY w_ins ON documents AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) IN ('owner','admin','editor'));
CREATE POLICY w_upd ON documents AS RESTRICTIVE FOR UPDATE TO app_api USING (read_principals && app.principals() AND (SELECT app.member_role()) IN ('owner','admin','editor'));
CREATE POLICY w_del ON documents AS RESTRICTIVE FOR DELETE TO app_api USING (read_principals && app.principals() AND (SELECT app.member_role()) IN ('owner','admin','editor'));
DO $$ DECLARE t text; c text; BEGIN
  -- Rows attached to a document: only by an editor who can read that document
  FOREACH t IN ARRAY ARRAY['document_grants','document_versions','document_tags'] LOOP
    EXECUTE format('CREATE POLICY w_ins ON %I AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK (document_id IN (SELECT id FROM documents) AND (SELECT app.member_role()) IN (''owner'',''admin'',''editor''))', t);
    FOREACH c IN ARRAY ARRAY['UPDATE','DELETE'] LOOP
      EXECUTE format('CREATE POLICY w_%s ON %I AS RESTRICTIVE FOR %s TO app_api USING (document_id IN (SELECT id FROM documents) AND (SELECT app.member_role()) IN (''owner'',''admin'',''editor''))', lower(c), t, c);
    END LOOP;
  END LOOP;
  -- Administration: admins and owners only
  FOREACH t IN ARRAY ARRAY['teams','team_members','invitations','model_configs','connectors','workspaces','knowledge_bases'] LOOP
    EXECUTE format('CREATE POLICY w_ins ON %I AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) IN (''owner'',''admin''))', t);
    FOREACH c IN ARRAY ARRAY['UPDATE','DELETE'] LOOP
      EXECUTE format('CREATE POLICY w_%s ON %I AS RESTRICTIVE FOR %s TO app_api USING ((SELECT app.member_role()) IN (''owner'',''admin''))', lower(c), t, c);
    END LOOP;
  END LOOP;
END $$;
CREATE POLICY w_ins ON kb_grants AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) IN ('owner','admin') OR app.manages_kb(kb_id));
CREATE POLICY w_upd ON kb_grants AS RESTRICTIVE FOR UPDATE TO app_api USING ((SELECT app.member_role()) IN ('owner','admin') OR app.manages_kb(kb_id));
CREATE POLICY w_del ON kb_grants AS RESTRICTIVE FOR DELETE TO app_api USING ((SELECT app.member_role()) IN ('owner','admin') OR app.manages_kb(kb_id));
-- Only an owner may create, change or remove an owner
CREATE POLICY w_ins ON memberships AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK ((SELECT app.member_role()) = 'owner' OR ((SELECT app.member_role()) = 'admin' AND role <> 'owner'));
CREATE POLICY w_upd ON memberships AS RESTRICTIVE FOR UPDATE TO app_api USING ((SELECT app.member_role()) = 'owner' OR ((SELECT app.member_role()) = 'admin' AND role <> 'owner'));
CREATE POLICY w_del ON memberships AS RESTRICTIVE FOR DELETE TO app_api USING ((SELECT app.member_role()) = 'owner' OR ((SELECT app.member_role()) = 'admin' AND role <> 'owner'));
CREATE POLICY w_keys ON api_keys AS RESTRICTIVE TO app_api USING (user_id = app.user_id() OR (SELECT app.member_role()) IN ('owner','admin')) WITH CHECK (user_id = app.user_id());
-- The API never writes the search index, extracted facts or billing state
REVOKE INSERT, UPDATE, DELETE ON chunks, chunk_embeddings, chunk_terms, extractions, document_relations, subscriptions, organizations FROM app_api;
GRANT UPDATE (name, settings) ON organizations TO app_api;
CREATE POLICY w_upd ON organizations AS RESTRICTIVE FOR UPDATE TO app_api USING (id = app.org_id() AND (SELECT app.member_role()) IN ('owner','admin'));
-- Personal rows are private even inside the organization
CREATE POLICY own ON notifications AS RESTRICTIVE TO app_api USING (user_id = app.user_id());
CREATE POLICY own ON agent_runs AS RESTRICTIVE TO app_api USING (user_id = app.user_id());
CREATE POLICY own ON agent_steps AS RESTRICTIVE TO app_api USING (run_id IN (SELECT id FROM agent_runs));
CREATE POLICY own ON message_citations AS RESTRICTIVE TO app_api USING (message_id IN (SELECT id FROM messages));
CREATE POLICY own ON feedback AS RESTRICTIVE TO app_api USING (user_id = app.user_id());
-- Records that must stay as written
REVOKE UPDATE, DELETE ON query_events, llm_calls, jobs FROM app_api;
-- Hashes and encrypted secrets are never readable, only replaceable. Sign-in compares them inside a function.
DO $$ DECLARE t text; cols text; BEGIN
  FOREACH t IN ARRAY ARRAY['users','sessions','invitations','api_keys','model_configs','connectors'] LOOP
    SELECT string_agg(quote_ident(column_name), ', ') INTO cols FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = t AND column_name !~ '(_hash|_ciphertext)$';
    EXECUTE format('REVOKE SELECT ON %I FROM app_api', t);
    EXECUTE format('GRANT SELECT (%s) ON %I TO app_api', cols, t);
  END LOOP;
END $$;
REVOKE INSERT, UPDATE, DELETE ON users FROM app_api;
GRANT UPDATE (name, password_hash) ON users TO app_api;
REVOKE INSERT, UPDATE, DELETE ON sessions FROM app_api;
GRANT UPDATE (revoked_at) ON sessions TO app_api;
-- Functions are executable by everyone unless this is taken away. Policies need these five.
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.org_id(), app.user_id(), app.principals(), app.member_role(), app.manages_kb(uuid) TO app_api, app_worker;
-- Sign-in, sign-up and invitation acceptance run before a context exists; they get narrow SECURITY DEFINER functions in Phase 5.
