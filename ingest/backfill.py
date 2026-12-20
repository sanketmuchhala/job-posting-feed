"""Backfill classification and enrichment for stored jobs, without fetching anything.

    uv run python -m ingest.backfill --dry-run          # counts what would change; writes nothing
    uv run python -m ingest.backfill [--batch 500] [--resume-after JOB_ID] [--only classify|enrich]
    uv run python -m ingest.backfill --rebuild-fts      # SQLite: rebuild the FTS index (e.g. after VACUUM)

Batched in id order (keyset), committed per batch, resumable with --resume-after, and idempotent: only
rows never processed or processed by an older taxonomy/enrichment version are touched, so a second run
changes nothing. Manual classification overrides are applied, never removed. Records, ids and apply URLs
are not modified.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from db import classification as cls
from db import enrichment
from db.store import DB, connect


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def backfill_enrich(db: DB, after: str = "", batch: int = 500, dry_run: bool = False,
                    max_rows: int | None = None) -> tuple[int, int, str]:
    """Returns (rows processed, batches, last id). max_rows stops early (the rest stay stale for next time)."""
    done = batches = 0
    last = after
    while max_rows is None or done < max_rows:
        ids = enrichment.stale_batch(db, last, batch)
        if not ids:
            break
        if not dry_run:
            now = _now()
            for jid in ids:
                enrichment.apply(db, jid, now)
            db.commit()
        done += len(ids)
        batches += 1
        last = ids[-1]
        print(f"enrich batch {batches}: {len(ids)} row(s), resume with --resume-after {last}", file=sys.stderr)
    return done, batches, last


def backfill_classify(db: DB, after: str = "", batch: int = 500, dry_run: bool = False) -> tuple[int, int, str]:
    changed = batches = 0
    last = after
    while True:
        changes, new_last = cls.reclassify_batch(db, _now(), after=last, batch=batch, stale_only=True,
                                                 dry_run=dry_run)
        if not new_last:
            break
        changed += len(changes)
        batches += 1
        last = new_last
    return changed, batches, last


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Backfill classification and enrichment.")
    ap.add_argument("--database-url", default=None)
    ap.add_argument("--batch", type=int, default=500)
    ap.add_argument("--resume-after", default="")
    ap.add_argument("--only", choices=["classify", "enrich"], default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rebuild-fts", action="store_true")
    args = ap.parse_args(argv)
    db = connect(args.database_url)
    try:
        if args.rebuild_fts:
            if db.dialect != "sqlite":
                print("Postgres keeps search_tsv current automatically; nothing to rebuild")
                return 0
            db.execute("INSERT INTO jobs_fts (jobs_fts) VALUES ('rebuild')")
            db.commit()
            print("rebuilt jobs_fts")
            return 0
        verb = "would" if args.dry_run else "did"
        if args.only != "enrich":
            n, b, _ = backfill_classify(db, args.resume_after, args.batch, args.dry_run)
            print(f"classification: {verb} change {n} job(s) in {b} batch(es)")
        if args.only != "classify":
            n, b, _ = backfill_enrich(db, args.resume_after, args.batch, args.dry_run)
            print(f"enrichment: {verb} process {n} job(s) in {b} batch(es)")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
