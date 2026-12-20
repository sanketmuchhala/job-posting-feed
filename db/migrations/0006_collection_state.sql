CREATE TABLE collection_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL DEFAULT 0,
    last_started_at TEXT,
    last_completed_at TEXT,
    last_successful_at TEXT,
    health TEXT NOT NULL DEFAULT 'unknown'
);
INSERT INTO collection_state (id) VALUES (1);
