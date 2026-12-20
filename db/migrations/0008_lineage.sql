-- Lineage, reposts, two-poll closures and technology tags (ingest/lineage.py, ingest/enrich/stack.py).
-- Additive: existing rows keep every value; lineage is filled by the next run.
ALTER TABLE jobs ADD COLUMN lineage_id TEXT;
ALTER TABLE jobs ADD COLUMN lineage_loc TEXT;
ALTER TABLE jobs ADD COLUMN simhash TEXT;
ALTER TABLE jobs ADD COLUMN missed_polls INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN repost_count_90d INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN stack_tags TEXT NOT NULL DEFAULT '[]';
ALTER TABLE jobs ADD COLUMN ai_coding_tools TEXT NOT NULL DEFAULT '[]';
CREATE INDEX jobs_lineage ON jobs (lineage_id);
CREATE INDEX jobs_lineage_pending ON jobs (lineage_id, first_seen_at);

-- A closed posting that came back (same ATS id): input to repost counting.
CREATE TABLE job_reopens (
    job_id      TEXT NOT NULL,
    closed_at   TEXT NOT NULL,
    reopened_at TEXT NOT NULL
);
CREATE INDEX job_reopens_job ON job_reopens (job_id);

-- Facts about the pipeline itself (pipeline_start: when observation began, for unbiased lifespans).
CREATE TABLE pipeline_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
