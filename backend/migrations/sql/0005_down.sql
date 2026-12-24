DROP FUNCTION app.enqueue_embeddings(smallint);
DELETE FROM jobs WHERE kind IN ('search.terms', 'search.embed');
DROP INDEX chunk_embeddings_5; DROP INDEX chunk_embeddings_4; DROP INDEX chunk_embeddings_3; DROP INDEX chunk_embeddings_2; DROP INDEX chunk_embeddings_1;
DELETE FROM chunk_embeddings; DELETE FROM chunk_terms;
ALTER TABLE document_versions DROP COLUMN words, DROP COLUMN embedded_by;
DELETE FROM embedding_models;
ALTER TABLE chunk_terms DROP CONSTRAINT chunk_terms_pkey, DROP COLUMN length;
ALTER TABLE chunk_terms ADD PRIMARY KEY (kb_id, term, chunk_id) INCLUDE (tf, document_id, org_id);
