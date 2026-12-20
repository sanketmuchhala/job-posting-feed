"""Keep the main database small: move what is more than DAYS old and no longer live into an archive database.

    uv run python -m db.archive --main data/main.db --archive data/archive.db [--days 30] [--dry-run]

Moved (with everything that references them):
  - jobs that are no longer active (closed or expired) and changed status more than DAYS ago, with their
    job_postings, job_locations and classification_overrides rows
  - ingest_log rows and quarantine records older than DAYS

Kept in main, whatever their age:
  - every active job. An open listing is still on the employer's board; archiving it would make the next
    run see it as brand new (new first-seen date, lost history) and the board would lose it until then.
  - jobs closed within the last DAYS, so a job that reappears is recognised as the same job.

Both files are SQLite and are attached to one connection, so the move is a single atomic transaction:
rows are copied into the archive, counted, and only then deleted from main. Nothing is deleted outright.
Archive rows are never touched again except to be replaced by a newer copy of the same job.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from db.store import DB, migrate

DAYS = 30


@dataclass
class ArchiveReport:
    cutoff: str
    moved: dict[str, int] = field(default_factory=dict)


def _cols(con: sqlite3.Connection, schema: str, table: str) -> str:
    return ", ".join(r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})"))


def archive(main_path: str, archive_path: str, days: int = DAYS, now: datetime | None = None,
            dry_run: bool = False) -> ArchiveReport:
    for path in (main_path, archive_path):  # both at the current schema before anything moves
        db = DB(f"sqlite:///{path}")
        migrate(db)
        db.close()
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = ArchiveReport(cutoff=cutoff)
    con = sqlite3.connect(main_path, isolation_level=None)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("ATTACH DATABASE ? AS arc", (archive_path,))
        con.execute("BEGIN IMMEDIATE")
        con.execute("CREATE TEMP TABLE moving AS SELECT id FROM main.jobs "
                    "WHERE status <> 'active' AND COALESCE(status_changed_at, last_seen_at) < ?", (cutoff,))
        by_job = {
            "jobs": "id IN (SELECT id FROM moving)",
            "job_postings": "job_id IN (SELECT id FROM moving)",
            "job_locations": "job_id IN (SELECT id FROM moving)",
            "classification_overrides": "job_id IN (SELECT id FROM moving)",
        }
        by_age = {"ingest_log": ("run_at < ?", (cutoff,)), "quarantine": ("seen_at < ?", (cutoff,))}
        plan = [(t, w, ()) for t, w in by_job.items()] + [(t, w, p) for t, (w, p) in by_age.items()]
        for table, where, params in plan:  # parents first on insert
            cols = _cols(con, "main", table)
            ((n,),) = con.execute(f"SELECT COUNT(*) FROM main.{table} WHERE {where}", params)
            report.moved[table] = n
            if not n or dry_run:
                continue
            if table == "jobs":  # a re-archived job: replace the older archived copy and its children
                for child in ("job_postings", "job_locations", "classification_overrides"):
                    con.execute(f"DELETE FROM arc.{child} WHERE job_id IN (SELECT id FROM moving)")
            verb = "INSERT" if table == "ingest_log" else "INSERT OR REPLACE"  # ingest_log has no key
            cur = con.execute(f"{verb} INTO arc.{table} ({cols}) SELECT {cols} FROM main.{table} WHERE {where}",
                              params)
            if cur.rowcount != n:
                raise RuntimeError(f"{table}: {n} rows to move but {cur.rowcount} copied")
        if dry_run:
            con.execute("ROLLBACK")
            return report
        for table, where, params in reversed(plan):  # children first on delete
            if report.moved[table]:
                cur = con.execute(f"DELETE FROM main.{table} WHERE {where}", params)
                if cur.rowcount != report.moved[table]:
                    raise RuntimeError(f"{table}: expected to remove {report.moved[table]}, removed {cur.rowcount}")
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="db.archive", description=__doc__.split("\n\n")[0])
    ap.add_argument("--main", required=True, help="path of the main SQLite database")
    ap.add_argument("--archive", required=True, help="path of the archive SQLite database (created if missing)")
    ap.add_argument("--days", type=int, default=DAYS)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    r = archive(a.main, a.archive, a.days, dry_run=a.dry_run)
    moved = ", ".join(f"{t} {n}" for t, n in r.moved.items())
    print(f"{'would move' if a.dry_run else 'moved'} (closed/old before {r.cutoff}): {moved}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
