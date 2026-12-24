DROP POLICY admins_read ON invitations; DROP POLICY admins_read ON audit_log; DROP POLICY w_del ON memberships;
CREATE POLICY w_del ON memberships AS RESTRICTIVE FOR DELETE TO app_api USING ((SELECT app.member_role()) = 'owner' OR ((SELECT app.member_role()) = 'admin' AND role <> 'owner'));
DROP TRIGGER teams_drop_grants ON teams; DROP TRIGGER memberships_drop_grants ON memberships; DROP TRIGGER memberships_keep_owner ON memberships;
DROP FUNCTION app.drop_grants(), app.keep_owner(), app.sign_up_invited(bytea, text, text), app.accept_invitation(bytea, uuid),
  app.invitation(bytea), app.sign_up(text, text, text, text, text), app.create_organization(uuid, text, text), app.membership(uuid, uuid),
  app.resolve_key(bytea), app.resolve_session(bytea, int), app.open_session(uuid, bytea, inet, text, int), app.my_password_hash(), app.credentials(text);
DROP INDEX invitations_pending; DROP INDEX sessions_user; ALTER TABLE sessions DROP COLUMN last_seen_at;
DROP POLICY w_ins ON api_keys; DROP POLICY w_keys ON api_keys;
CREATE POLICY w_keys ON api_keys AS RESTRICTIVE TO app_api USING (user_id = app.user_id() OR (SELECT app.member_role()) IN ('owner','admin')) WITH CHECK (user_id = app.user_id());
GRANT UPDATE, DELETE ON api_keys TO app_api;
