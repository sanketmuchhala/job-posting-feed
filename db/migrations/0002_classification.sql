-- CS classification (additive). Existing rows get status 'pending' until classified or backfilled.
-- Overrides live in their own table, which the classifier never writes, so they survive re-ingest,
-- reclassification and taxonomy upgrades.

ALTER TABLE jobs ADD COLUMN category TEXT;
ALTER TABLE jobs ADD COLUMN subcategory TEXT;
ALTER TABLE jobs ADD COLUMN classification_confidence REAL;
ALTER TABLE jobs ADD COLUMN classification_status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE jobs ADD COLUMN classification_source TEXT NOT NULL DEFAULT 'rules';
ALTER TABLE jobs ADD COLUMN classification_version TEXT;
ALTER TABLE jobs ADD COLUMN classification_evidence TEXT;
ALTER TABLE jobs ADD COLUMN classified_at TEXT;
ALTER TABLE jobs ADD COLUMN seniority TEXT NOT NULL DEFAULT 'unknown';

CREATE INDEX jobs_status_category ON jobs (status, category, subcategory);
CREATE INDEX jobs_classification_status ON jobs (classification_status, classification_confidence);

CREATE TABLE classification_overrides (
    job_id      TEXT PRIMARY KEY REFERENCES jobs (id),
    status      TEXT NOT NULL CHECK (status IN ('classified', 'non_cs')),
    category    TEXT,
    subcategory TEXT,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    CHECK ((status = 'classified' AND category IS NOT NULL AND subcategory IS NOT NULL)
        OR (status = 'non_cs' AND category IS NULL AND subcategory IS NULL))
);
