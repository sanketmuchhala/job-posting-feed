"""One-time bootstrap: copy the trusted SQLite database into an empty Postgres, keeping every row,
id, first-seen date, classification, override and quarantine record.

    uv run python -m db.copy_to_postgres --from sqlite:///data/jobs.db --to postgresql://...

Refuses to run if the target already has jobs (never overwrites production). Migrates the target first,
copies table by table in one transaction, checks row counts and an (id, apply_url) hash, then runs ANALYZE.
"""

from __future__ import annotations

import argparse
import hashlib
import sys

from db.store import DB, migrate

TABLES = ["jobs", "job_postings", "job_locations", "quarantine", "ingest_log", "classification_overrides"]
SKIP_COLUMNS = {"jobs": {"search_tsv"}}  # generated on Postgres


def columns(db: DB, table: str) -> list[str]:
    if db.dialect == "sqlite":
        return [r[1] for r in db.query(f"PRAGMA table_info({table})")]
    return [r[0] for r in db.query(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
        (table,))]


def fingerprint(db: DB) -> str:
    h = hashlib.sha256()
    for jid, url in db.query("SELECT id, apply_url FROM jobs ORDER BY id"):
        h.update(f"{jid}\t{url}\n".encode())
    return h.hexdigest()


def copy(src: DB, dst: DB, batch: int = 1000) -> dict[str, int]:
    migrate(dst)
    if dst.query("SELECT COUNT(*) FROM jobs")[0][0]:
        raise SystemExit("target already has jobs; refusing to overwrite")
    counts = {}
    for table in TABLES:
        cols = [c for c in columns(src, table) if c in set(columns(dst, table)) - SKIP_COLUMNS.get(table, set())]
        names = ", ".join(cols)
        marks = ", ".join("?" * len(cols))
        rows = src.query(f"SELECT {names} FROM {table}")
        sql = f"INSERT INTO {table} ({names}) VALUES ({marks})"
        if dst.dialect == "postgres":
            sql = sql.replace("?", "%s")
        cur = dst.conn.cursor()
        for i in range(0, len(rows), batch):
            # executemany: psycopg 3 pipelines the batch, so a remote database costs one round trip per batch
            # instead of one per row (row by row, 60k rows over the internet took longer than a CI job may run)
            cur.executemany(sql, [tuple(r) for r in rows[i:i + batch]])
        counts[table] = len(rows)
    dst.commit()
    for table, n in counts.items():
        got = dst.query(f"SELECT COUNT(*) FROM {table}")[0][0]
        if got != n:
            raise SystemExit(f"{table}: copied {n} rows but target has {got}")
    if fingerprint(src) != fingerprint(dst):
        raise SystemExit("(id, apply_url) fingerprint differs after copy")
    dst.execute("ANALYZE")  # without fresh statistics Postgres picks 10x slower plans for location filters
    dst.commit()
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="db.copy_to_postgres")
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    a = ap.parse_args(argv)
    src, dst = DB(a.src), DB(a.dst)
    try:
        counts = copy(src, dst)
    finally:
        src.close()
        dst.close()
    print("copied: " + ", ".join(f"{t} {n}" for t, n in counts.items()) + "; counts and fingerprint match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
