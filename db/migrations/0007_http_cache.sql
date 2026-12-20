-- HTTP validators (ETag / Last-Modified) per board URL, for conditional GETs. Kept inside the database so
-- they always describe the same data: a run whose database is not stored leaves no validators behind.
CREATE TABLE http_cache (
    url           TEXT PRIMARY KEY,
    etag          TEXT,
    last_modified TEXT,
    updated_at    TEXT NOT NULL
);
