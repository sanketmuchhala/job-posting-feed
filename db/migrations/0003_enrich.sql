-- Enrichment (additive). Existing rows keep every value; new columns start NULL / 'unknown' until
-- enriched by ingest or `python -m ingest.backfill`. posted_at (from 0001) remains the original posting time.

ALTER TABLE jobs ADD COLUMN source_meta TEXT NOT NULL DEFAULT '{}';
ALTER TABLE jobs ADD COLUMN city TEXT;
ALTER TABLE jobs ADD COLUMN region TEXT;
ALTER TABLE jobs ADD COLUMN country TEXT;
ALTER TABLE jobs ADD COLUMN remote_scope TEXT;
ALTER TABLE jobs ADD COLUMN work_mode TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE jobs ADD COLUMN work_mode_evidence TEXT;
ALTER TABLE jobs ADD COLUMN salary_min REAL;
ALTER TABLE jobs ADD COLUMN salary_max REAL;
ALTER TABLE jobs ADD COLUMN salary_currency TEXT;
ALTER TABLE jobs ADD COLUMN salary_period TEXT;
ALTER TABLE jobs ADD COLUMN salary_text TEXT;
ALTER TABLE jobs ADD COLUMN salary_source TEXT;
ALTER TABLE jobs ADD COLUMN visa_sponsorship TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE jobs ADD COLUMN visa_evidence TEXT;
ALTER TABLE jobs ADD COLUMN enrich_version TEXT;
ALTER TABLE jobs ADD COLUMN enriched_at TEXT;

CREATE INDEX jobs_status_posted ON jobs (status, posted_at);
CREATE INDEX jobs_seniority ON jobs (status, seniority);
CREATE INDEX jobs_work_mode ON jobs (status, work_mode);
CREATE INDEX jobs_country ON jobs (status, country);
CREATE INDEX jobs_salary ON jobs (salary_currency, salary_period, salary_max);
CREATE INDEX jobs_visa ON jobs (status, visa_sponsorship);
CREATE INDEX jobs_enrich_version ON jobs (enrich_version);

-- Every location of a multi-location posting (position 0 is the primary one).
CREATE TABLE job_locations (
    job_id   TEXT NOT NULL REFERENCES jobs (id),
    position INTEGER NOT NULL,
    raw      TEXT NOT NULL DEFAULT '',
    city     TEXT,
    region   TEXT,
    country  TEXT,
    remote   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (job_id, position)
);
CREATE INDEX job_locations_place ON job_locations (country, region, city);
