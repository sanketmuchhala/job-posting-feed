"""Copy the SQLite job database into Postgres, keeping every row, id, first-seen date, classification,
override and quarantine record.

    # one-time bootstrap into an empty database
    uv run python -m db.copy_to_postgres --from sqlite:///data/jobs.db --to postgresql://...
    # publish: replace the Postgres contents with the collector's SQLite working copy
    uv run python -m db.copy_to_postgres --from sqlite:///data/jobs.db --to postgresql://... --replace

Without --replace it refuses a target that already has jobs. With --replace it refuses a source with
fewer than half the target's jobs (a broken or empty working copy must not wipe production). Either way
the target is migrated first and the copy is ONE transaction: readers (the API) keep seeing the previous
data until the commit, and any failure rolls back to it. Row counts and an (id, apply_url) fingerprint
are checked before the commit; ANALYZE runs after it.

Why publish instead of collecting straight into Postgres: the collector issues ~15 queries per job, which
over the internet (GitHub runner -> Railway) takes over an hour; on local SQLite it takes seconds, and
this bulk copy about a minute.
"""

from __future__ import annotations

import argparse
import hashlib
import sys

from db.store import DB, migrate

# Insert order; deletes run in reverse.
TABLES = ["jobs", "job_postings", "job_locations", "quarantine", "ingest_log", "classification_overrides",
          "collection_state"]
SKIP_COLUMNS = {"jobs": {"search_tsv"}}  # generated on Postgres
MIN_SOURCE_RATIO = 0.5


def columns(db: DB, table: str) -> list[str]:
    if db.dialect == "sqlite":
        return [r[1] for r in db.query(f"PRAGMA table_info({table})")]
    return [r[0] for r in db.query(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
        (table,))]


def tables_of(db: DB) -> set[str]:
    if db.dialect == "sqlite":
        return {r[0] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {r[0] for r in db.query("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def fingerprint(db: DB) -> str:
    h = hashlib.sha256()
    for jid, url in db.query("SELECT id, apply_url FROM jobs ORDER BY id"):
        h.update(f"{jid}\t{url}\n".encode())
    return h.hexdigest()


def _abort(dst: DB, message: str):
    dst.conn.rollback()
    raise SystemExit(message + "; rolled back, target unchanged")


def copy(src: DB, dst: DB, batch: int = 1000, replace: bool = False) -> dict[str, int]:
    migrate(dst)
    ((have,),) = dst.query("SELECT COUNT(*) FROM jobs")
    ((incoming,),) = src.query("SELECT COUNT(*) FROM jobs")
    if have and not replace:
        raise SystemExit("target already has jobs; refusing to overwrite (use --replace to publish)")
    if replace and incoming < have * MIN_SOURCE_RATIO:
        raise SystemExit(f"source has {incoming} jobs but target has {have}; refusing to replace with so few")
    tables = [t for t in TABLES if t in tables_of(src)]
    for table in reversed(TABLES):  # DELETE, not TRUNCATE: readers are not blocked while this runs
        if replace or table == "collection_state":  # (bootstrap: only the migration's placeholder row)
            dst.execute(f"DELETE FROM {table}")
    counts = {}
    for table in tables:
        dst_cols = set(columns(dst, table)) - SKIP_COLUMNS.get(table, set())
        cols = [c for c in columns(src, table) if c in dst_cols]
        names = ", ".join(cols)
        sql = f"INSERT INTO {table} ({names}) VALUES ({', '.join('?' * len(cols))})"
        if dst.dialect == "postgres":
            sql = sql.replace("?", "%s")
        rows = src.query(f"SELECT {names} FROM {table}")
        cur = dst.conn.cursor()
        for i in range(0, len(rows), batch):
            # psycopg 3 pipelines executemany: about one round trip per batch instead of one per row
            cur.executemany(sql, [tuple(r) for r in rows[i:i + batch]])
        counts[table] = len(rows)
    if "collection_state" not in tables:  # an older source without the table: keep the placeholder row
        dst.execute("INSERT INTO collection_state (id) VALUES (1)")
    for table, n in counts.items():
        ((got,),) = dst.query(f"SELECT COUNT(*) FROM {table}")
        if got != n:
            _abort(dst, f"{table}: copied {n} rows but target has {got}")
    if fingerprint(src) != fingerprint(dst):
        _abort(dst, "(id, apply_url) fingerprint differs after copy")
    dst.commit()
    dst.execute("ANALYZE")  # without fresh statistics Postgres picks 10x slower plans for location filters
    dst.commit()
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="db.copy_to_postgres")
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--replace", action="store_true", help="publish: replace the target's contents")
    a = ap.parse_args(argv)
    src, dst = DB(a.src), DB(a.dst)
    try:
        counts = copy(src, dst, replace=a.replace)
    finally:
        src.close()
        dst.close()
    print(("published" if a.replace else "copied") + ": " + ", ".join(f"{t} {n}" for t, n in counts.items())
          + "; counts and fingerprint match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
