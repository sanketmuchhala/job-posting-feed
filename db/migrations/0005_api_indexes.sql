-- Covering index for /api/jobs filters, facet counts and sorts: the enrichment columns were appended
-- after the large description column, so answering from the index avoids reading row payloads.
-- Measured on 15,156 real rows (SQLite): a free-text + country + seniority query with facets went from
-- 3.3 s to 0.06 s. ANALYZE gives the planner statistics.
CREATE INDEX jobs_api_cover ON jobs (
    status, classification_status, category, subcategory, seniority, work_mode, visa_sponsorship,
    company_slug, ats, remote_scope, posted_at, first_seen_at, salary_currency, salary_period,
    salary_min, salary_max, id
);
ANALYZE;
