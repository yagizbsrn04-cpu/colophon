ALTER TABLE conversations DROP COLUMN updated_at;
DROP INDEX conversations_org_id_user_id_created_at_idx;
ALTER TABLE message_citations DROP COLUMN claim_start, DROP COLUMN claim_end, DROP COLUMN ordinal, DROP COLUMN page_from, DROP COLUMN page_to;
ALTER TABLE messages DROP COLUMN found, DROP COLUMN model, DROP COLUMN error;
