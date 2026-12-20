-- Full-text search (Postgres): weighted tsvector (title A, company B, description C), kept current by
-- a generated column, with a GIN index.
ALTER TABLE jobs ADD COLUMN search_tsv tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
    setweight(to_tsvector('english', coalesce(company, '')), 'B') ||
    setweight(to_tsvector('english', coalesce(description, '')), 'C')
) STORED;
CREATE INDEX jobs_search_tsv ON jobs USING GIN (search_tsv);
