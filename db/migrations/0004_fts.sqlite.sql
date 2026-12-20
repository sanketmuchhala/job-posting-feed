-- Full-text search (SQLite FTS5, external content over jobs). Statements are separated by
-- "-- statement-breakpoint" because trigger bodies contain semicolons.
-- jobs has a TEXT primary key, so its implicit rowid can change on VACUUM: after a VACUUM run
-- `python -m ingest.backfill --rebuild-fts` (INSERT INTO jobs_fts(jobs_fts) VALUES('rebuild')).
CREATE VIRTUAL TABLE jobs_fts USING fts5(
    title, company, description,
    content='jobs', content_rowid='rowid',
    tokenize='porter unicode61 remove_diacritics 2'
);
-- statement-breakpoint
CREATE TRIGGER jobs_fts_ai AFTER INSERT ON jobs BEGIN
    INSERT INTO jobs_fts (rowid, title, company, description)
    VALUES (new.rowid, new.title, new.company, new.description);
END;
-- statement-breakpoint
CREATE TRIGGER jobs_fts_ad AFTER DELETE ON jobs BEGIN
    INSERT INTO jobs_fts (jobs_fts, rowid, title, company, description)
    VALUES ('delete', old.rowid, old.title, old.company, old.description);
END;
-- statement-breakpoint
CREATE TRIGGER jobs_fts_au AFTER UPDATE OF title, company, description ON jobs BEGIN
    INSERT INTO jobs_fts (jobs_fts, rowid, title, company, description)
    VALUES ('delete', old.rowid, old.title, old.company, old.description);
    INSERT INTO jobs_fts (rowid, title, company, description)
    VALUES (new.rowid, new.title, new.company, new.description);
END;
-- statement-breakpoint
INSERT INTO jobs_fts (jobs_fts) VALUES ('rebuild');
