INSERT INTO embedding_models (id, name, revision, dimensions) VALUES
  (1, 'intfloat/multilingual-e5-small', 'sha256:ca456c06b3a9', 384), (2, 'intfloat/multilingual-e5-base', 'sha256:84a4d426f7e8', 768),
  (3, 'Xenova/bge-m3 (int8)', 'sha256:0826f8c1ab9e', 1024), (4, 'Snowflake/snowflake-arctic-embed-l-v2.0 (int8)', 'sha256:4b164a8bd09d', 1024),
  (5, 'onnx-community/Qwen3-Embedding-0.6B-ONNX (int8)', 'sha256:87cd124e0ef1', 1024);
-- One index for each model. Only the rows of its model are in it, so the unused ones stay empty.
CREATE INDEX chunk_embeddings_1 ON chunk_embeddings USING hnsw ((embedding::vector(384)) vector_cosine_ops) WHERE model_id = 1;
CREATE INDEX chunk_embeddings_2 ON chunk_embeddings USING hnsw ((embedding::vector(768)) vector_cosine_ops) WHERE model_id = 2;
CREATE INDEX chunk_embeddings_3 ON chunk_embeddings USING hnsw ((embedding::vector(1024)) vector_cosine_ops) WHERE model_id = 3;
CREATE INDEX chunk_embeddings_4 ON chunk_embeddings USING hnsw ((embedding::vector(1024)) vector_cosine_ops) WHERE model_id = 4;
CREATE INDEX chunk_embeddings_5 ON chunk_embeddings USING hnsw ((embedding::vector(1024)) vector_cosine_ops) WHERE model_id = 5;

-- Ranking needs the length of a passage with every term, and totals for each document. Kept here, a search reads only the index
-- and no passages. The table is still empty: nothing wrote to it before this version.
DELETE FROM chunk_terms;
ALTER TABLE chunk_terms DROP CONSTRAINT chunk_terms_pkey, ADD COLUMN length int NOT NULL;
ALTER TABLE chunk_terms ADD PRIMARY KEY (kb_id, term, chunk_id) INCLUDE (tf, length, document_id, org_id);
ALTER TABLE document_versions ADD COLUMN words bigint, ADD COLUMN embedded_by smallint REFERENCES embedding_models;  -- the model whose vectors are complete

-- Passages from before this version have no search terms yet
INSERT INTO jobs (org_id, kind, idempotency_key, payload)
  SELECT DISTINCT org_id, 'search.terms', 'upgrade:' || document_id, jsonb_build_object('document_id', document_id) FROM chunks
  ON CONFLICT DO NOTHING;

-- Finds documents without vectors of the model in use: new model, or a job that was given up more than a day ago
CREATE FUNCTION app.enqueue_embeddings(model smallint) RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH missing AS (
    SELECT d.org_id, d.id AS document_id FROM documents d JOIN document_versions v ON v.id = d.current_version_id
    WHERE v.embedded_by IS DISTINCT FROM model AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id)),
  added AS (
    INSERT INTO jobs (org_id, kind, idempotency_key, payload)
    SELECT org_id, 'search.embed', gen_random_uuid()::text, jsonb_build_object('document_id', document_id, 'model_id', model) FROM missing m
    WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.org_id = m.org_id AND j.kind = 'search.embed' AND j.payload ->> 'document_id' = m.document_id::text
                      AND (j.payload ->> 'model_id')::int = model
                      AND (j.status IN ('pending', 'dispatched', 'running') OR (j.status = 'dead' AND j.created_at > now() - interval '1 day')))
    RETURNING 1)
  SELECT count(*)::int FROM added $$;
REVOKE ALL ON FUNCTION app.enqueue_embeddings(smallint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.enqueue_embeddings(smallint) TO app_worker;
