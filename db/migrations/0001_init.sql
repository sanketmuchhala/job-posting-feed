-- Fresh schema for the direct-employer pipeline. Works on Postgres 13+ and SQLite 3.24+.
-- Timestamps are ISO-8601 UTC text, e.g. "2026-12-19T22:41:27Z".

CREATE TABLE jobs (
    id                TEXT PRIMARY KEY,
    ats               TEXT NOT NULL,
    company_slug      TEXT NOT NULL,
    external_id       TEXT NOT NULL,
    title             TEXT NOT NULL,
    company           TEXT NOT NULL,
    location          TEXT NOT NULL DEFAULT '',
    work_model        TEXT NOT NULL DEFAULT '',
    description       TEXT NOT NULL DEFAULT '',
    apply_url         TEXT NOT NULL CHECK (apply_url LIKE 'https://%'),
    apply_url_kind    TEXT NOT NULL CHECK (apply_url_kind IN ('employer', 'ats')),
    posted_at         TEXT,
    fetched_at        TEXT NOT NULL,
    first_seen_at     TEXT NOT NULL,
    last_seen_at      TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'closed', 'expired')),
    status_changed_at TEXT,
    last_checked_at   TEXT,
    last_check_status INTEGER,
    title_norm        TEXT NOT NULL,
    company_norm      TEXT NOT NULL,
    location_norm     TEXT NOT NULL
);
CREATE INDEX jobs_company_norm ON jobs (company_norm);
CREATE INDEX jobs_status ON jobs (status);

-- Every ATS record merged into a job (one row per ats + external_id).
CREATE TABLE job_postings (
    ats          TEXT NOT NULL,
    external_id  TEXT NOT NULL,
    company_slug TEXT NOT NULL,
    job_id       TEXT NOT NULL REFERENCES jobs (id),
    apply_url    TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (ats, external_id)
);
CREATE INDEX job_postings_job ON job_postings (job_id);
CREATE INDEX job_postings_board ON job_postings (ats, company_slug);

-- Records that failed the validation gate (aggregator, shortener, foreign ATS page, ...). Never published.
CREATE TABLE quarantine (
    ats          TEXT NOT NULL,
    company_slug TEXT NOT NULL,
    external_id  TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    apply_url    TEXT NOT NULL DEFAULT '',
    reason       TEXT NOT NULL,
    seen_at      TEXT NOT NULL,
    PRIMARY KEY (ats, company_slug, external_id)
);

-- One row per board per run, including skipped sources and the reason.
CREATE TABLE ingest_log (
    run_at       TEXT NOT NULL,
    ats          TEXT NOT NULL,
    company_slug TEXT NOT NULL DEFAULT '',
    outcome      TEXT NOT NULL,
    jobs_seen    INTEGER NOT NULL DEFAULT 0,
    quarantined  INTEGER NOT NULL DEFAULT 0,
    message      TEXT NOT NULL DEFAULT ''
);
