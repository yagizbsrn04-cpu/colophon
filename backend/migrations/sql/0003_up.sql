ALTER TABLE sessions ADD COLUMN last_seen_at timestamptz NOT NULL DEFAULT now();
GRANT SELECT (last_seen_at) ON sessions TO app_api;  -- sessions is readable column by column
CREATE INDEX sessions_user ON sessions (user_id) WHERE revoked_at IS NULL;
CREATE UNIQUE INDEX invitations_pending ON invitations (org_id, email) WHERE accepted_at IS NULL;

-- ===== Before a tenant is known. The API role cannot read hashes, so comparing them happens here. =====
CREATE FUNCTION app.credentials(p_email text) RETURNS TABLE (user_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS
$$ SELECT id, u.password_hash FROM users u WHERE email = p_email::citext AND disabled_at IS NULL $$;

CREATE FUNCTION app.my_password_hash() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS
$$ SELECT password_hash FROM users WHERE id = app.user_id() AND disabled_at IS NULL $$;

CREATE FUNCTION app.open_session(p_user uuid, p_hash bytea, p_ip inet, p_agent text, p_days int) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  INSERT INTO sessions (user_id, token_hash, ip, user_agent, expires_at)
  SELECT id, p_hash, p_ip, left(p_agent, 400), now() + make_interval(days => p_days)
  FROM users WHERE id = p_user AND disabled_at IS NULL RETURNING id $$;

CREATE FUNCTION app.resolve_session(p_hash bytea, p_idle_days int) RETURNS TABLE (session_id uuid, user_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE s sessions%ROWTYPE; BEGIN
  SELECT x.* INTO s FROM sessions x JOIN users u ON u.id = x.user_id
    WHERE x.token_hash = p_hash AND x.revoked_at IS NULL AND x.expires_at > now()
      AND x.last_seen_at > now() - make_interval(days => p_idle_days) AND u.disabled_at IS NULL;
  IF NOT FOUND THEN RETURN; END IF;
  -- At most one write per session every five minutes
  UPDATE sessions SET last_seen_at = now() WHERE id = s.id AND last_seen_at < now() - interval '5 minutes';
  RETURN QUERY SELECT s.id, s.user_id;
END $$;

CREATE FUNCTION app.resolve_key(p_hash bytea) RETURNS TABLE (key_id uuid, user_id uuid, org_id uuid, scopes text[])
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE k api_keys%ROWTYPE; BEGIN
  SELECT x.* INTO k FROM api_keys x JOIN users u ON u.id = x.user_id
    WHERE x.key_hash = p_hash AND x.revoked_at IS NULL AND (x.expires_at IS NULL OR x.expires_at > now()) AND u.disabled_at IS NULL;
  IF NOT FOUND THEN RETURN; END IF;
  UPDATE api_keys SET last_used_at = now() WHERE id = k.id AND (last_used_at IS NULL OR last_used_at < now() - interval '5 minutes');
  RETURN QUERY SELECT k.id, k.user_id, k.org_id, k.scopes;
END $$;

CREATE FUNCTION app.membership(p_user uuid, p_org uuid) RETURNS TABLE (role text, team_ids uuid[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT m.role, ARRAY(SELECT team_id FROM team_members t WHERE t.org_id = p_org AND t.user_id = p_user)
  FROM memberships m WHERE m.org_id = p_org AND m.user_id = p_user $$;

CREATE FUNCTION app.create_organization(p_user uuid, p_name text, p_slug text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o uuid; BEGIN
  INSERT INTO organizations (name, slug) VALUES (p_name, p_slug) RETURNING id INTO o;
  INSERT INTO memberships (org_id, user_id, role) VALUES (o, p_user, 'owner');
  INSERT INTO workspaces (org_id, name) VALUES (o, p_name);
  INSERT INTO audit_log (org_id, actor_id, action, target_type, target_id) VALUES (o, p_user, 'organization.created', 'organization', o);
  RETURN o;
END $$;

CREATE FUNCTION app.sign_up(p_email text, p_name text, p_hash text, p_org text, p_slug text) RETURNS TABLE (user_id uuid, org_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE u uuid; BEGIN
  INSERT INTO users (email, name, password_hash) VALUES (p_email::citext, p_name, p_hash) RETURNING id INTO u;
  RETURN QUERY SELECT u, app.create_organization(u, p_org, p_slug);
END $$;

CREATE FUNCTION app.invitation(p_hash bytea) RETURNS TABLE (org_id uuid, org_name text, email text, role text, has_account boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT i.org_id, o.name, i.email::text, i.role, EXISTS (SELECT 1 FROM users u WHERE u.email = i.email)
  FROM invitations i JOIN organizations o ON o.id = i.org_id
  WHERE i.token_hash = p_hash AND i.accepted_at IS NULL AND i.expires_at > now() $$;

-- Returns NULL if the invitation is not valid or belongs to another address.
CREATE FUNCTION app.accept_invitation(p_hash bytea, p_user uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE i invitations%ROWTYPE; BEGIN
  SELECT x.* INTO i FROM invitations x JOIN users u ON u.email = x.email AND u.id = p_user
    WHERE x.token_hash = p_hash AND x.accepted_at IS NULL AND x.expires_at > now() FOR UPDATE OF x;
  IF NOT FOUND THEN RETURN NULL; END IF;
  UPDATE invitations SET accepted_at = now() WHERE id = i.id;
  INSERT INTO memberships (org_id, user_id, role) VALUES (i.org_id, p_user, i.role) ON CONFLICT DO NOTHING;
  INSERT INTO audit_log (org_id, actor_id, action, target_type, target_id) VALUES (i.org_id, p_user, 'invitation.accepted', 'user', p_user);
  RETURN i.org_id;
END $$;

CREATE FUNCTION app.sign_up_invited(p_hash bytea, p_name text, p_password_hash text) RETURNS TABLE (user_id uuid, org_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE u uuid; BEGIN
  INSERT INTO users (email, name, password_hash)
    SELECT x.email, p_name, p_password_hash FROM invitations x
    WHERE x.token_hash = p_hash AND x.accepted_at IS NULL AND x.expires_at > now() RETURNING id INTO u;
  IF u IS NULL THEN RETURN; END IF;
  RETURN QUERY SELECT u, app.accept_invitation(p_hash, u);
END $$;

-- ===== An organization always has an owner =====
CREATE FUNCTION app.keep_owner() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN
  IF OLD.role <> 'owner' OR (TG_OP = 'UPDATE' AND NEW.role = 'owner') THEN RETURN NULL; END IF;
  -- The lock makes two owners who demote each other at the same moment take turns.
  PERFORM 1 FROM organizations WHERE id = OLD.org_id FOR UPDATE;
  IF FOUND AND NOT EXISTS (SELECT 1 FROM memberships WHERE org_id = OLD.org_id AND role = 'owner') THEN
    RAISE EXCEPTION 'last owner' USING ERRCODE = 'CO001';
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER memberships_keep_owner AFTER UPDATE OR DELETE ON memberships FOR EACH ROW EXECUTE FUNCTION app.keep_owner();

-- Grants name a user or team without a foreign key, so they are removed with it. Otherwise a member who is invited
-- again years later would get old access back.
CREATE FUNCTION app.drop_grants() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE p uuid; BEGIN
  IF TG_TABLE_NAME = 'teams' THEN p := OLD.id; ELSE p := OLD.user_id; END IF;
  DELETE FROM kb_grants WHERE org_id = OLD.org_id AND principal_id = p;
  DELETE FROM document_grants WHERE org_id = OLD.org_id AND principal_id = p;
  RETURN NULL;
END $$;
CREATE TRIGGER memberships_drop_grants AFTER DELETE ON memberships FOR EACH ROW EXECUTE FUNCTION app.drop_grants();
CREATE TRIGGER teams_drop_grants AFTER DELETE ON teams FOR EACH ROW EXECUTE FUNCTION app.drop_grants();

-- ===== Policies =====
DROP POLICY w_del ON memberships;
CREATE POLICY w_del ON memberships AS RESTRICTIVE FOR DELETE TO app_api USING (user_id = app.user_id()
  OR (SELECT app.member_role()) = 'owner' OR ((SELECT app.member_role()) = 'admin' AND role <> 'owner'));
CREATE POLICY admins_read ON audit_log AS RESTRICTIVE FOR SELECT TO app_api USING ((SELECT app.member_role()) IN ('owner', 'admin'));
CREATE POLICY admins_read ON invitations AS RESTRICTIVE FOR SELECT TO app_api USING ((SELECT app.member_role()) IN ('owner', 'admin'));

DO $$ DECLARE f text; BEGIN
  FOREACH f IN ARRAY ARRAY['credentials(text)', 'my_password_hash()', 'open_session(uuid,bytea,inet,text,int)', 'resolve_session(bytea,int)',
    'resolve_key(bytea)', 'membership(uuid,uuid)', 'create_organization(uuid,text,text)', 'sign_up(text,text,text,text,text)',
    'invitation(bytea)', 'accept_invitation(bytea,uuid)', 'sign_up_invited(bytea,text,text)'] LOOP
    EXECUTE 'REVOKE ALL ON FUNCTION app.' || f || ' FROM PUBLIC';
    EXECUTE 'GRANT EXECUTE ON FUNCTION app.' || f || ' TO app_api';
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION app.keep_owner(), app.drop_grants() FROM PUBLIC;
-- An admin may revoke anyone's key but still only create own ones
DROP POLICY w_keys ON api_keys;
CREATE POLICY w_keys ON api_keys AS RESTRICTIVE TO app_api USING (user_id = app.user_id() OR (SELECT app.member_role()) IN ('owner', 'admin'));
CREATE POLICY w_ins ON api_keys AS RESTRICTIVE FOR INSERT TO app_api WITH CHECK (user_id = app.user_id());
REVOKE UPDATE, DELETE ON api_keys FROM app_api;
GRANT UPDATE (revoked_at) ON api_keys TO app_api;
