ALTER TABLE messages ADD COLUMN found boolean NOT NULL DEFAULT true, ADD COLUMN model text, ADD COLUMN error text;
-- Which part of the answer a source belongs to, and where the quote stands in the document
ALTER TABLE message_citations ADD COLUMN claim_start int NOT NULL DEFAULT 0, ADD COLUMN claim_end int NOT NULL DEFAULT 1,
  ADD COLUMN ordinal int, ADD COLUMN page_from int, ADD COLUMN page_to int, ADD CHECK (claim_start >= 0 AND claim_end > claim_start);
ALTER TABLE message_citations ALTER claim_start DROP DEFAULT, ALTER claim_end DROP DEFAULT;
CREATE INDEX ON conversations (org_id, user_id, created_at DESC);
ALTER TABLE conversations ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();
