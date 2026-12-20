"""Run the pipeline locally: fetch boards, normalize, classify, enrich, lineage, and report.

    uv run python scripts/ingest.py --limit-boards 15 --dry-run     # temp database, nothing kept
    uv run python scripts/ingest.py --database-url sqlite:///data/jobs.db --hour 9   # one hourly shard

--dry-run uses a throwaway SQLite database and prints a summary (boards, jobs, tiers, tags, compensation
coverage). --hour selects the boards due that UTC hour (tier A + one quarter of tier B); default: all.
Production runs go through ingest/cycle.py (GitHub Actions and Railway), which calls the same code.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db import store  # noqa: E402
from ingest import roster  # noqa: E402
from ingest.collect import collect  # noqa: E402
from ingest.config import load_companies  # noqa: E402
from ingest.http import PoliteClient  # noqa: E402
from ingest.public import record  # noqa: E402


def summary(db: store.DB, now: datetime) -> dict:
    cols = [c[1] for c in db.query("PRAGMA table_info(jobs)")]
    rows = [dict(zip(cols, r, strict=True)) for r in db.query("SELECT * FROM jobs WHERE status = 'active'")]
    recs = [record(r, now) for r in rows]
    return {
        "active_jobs": len(recs),
        "by_ats": dict(Counter(r["ats_provider"] for r in recs)),
        "by_category": dict(Counter(r["category"] for r in recs).most_common()),
        "by_seniority": dict(Counter(r["seniority"] or "null" for r in recs).most_common()),
        "staleness": dict(Counter(r["liveness"]["staleness_tier"] for r in recs)),
        "with_compensation": sum(1 for r in recs if r["compensation"]),
        "visa": dict(Counter(str(r["visa_sponsorship"]) for r in recs)),
        "top_stack_tags": Counter(t for r in recs for t in r["stack_tags"]).most_common(15),
        "ai_coding_tools": dict(Counter(t for r in recs for t in r["ai_coding_tools"])),
        "lineages": len({r["lineage_id"] for r in recs}),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit-boards", type=int, default=0, help="only the first N due boards")
    ap.add_argument("--dry-run", action="store_true", help="use a temporary database")
    ap.add_argument("--database-url")
    ap.add_argument("--hour", type=int, default=None, help="UTC hour shard (tier B); default: every board")
    ap.add_argument("--ats", help="only this provider")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    companies = roster.due(load_companies(), args.hour)
    if args.ats:
        companies = [c for c in companies if c.ats == args.ats]
    if args.limit_boards:
        companies = companies[: args.limit_boards]
    tmp = tempfile.TemporaryDirectory() if args.dry_run else None
    url = f"sqlite:///{tmp.name}/dry.db" if tmp else args.database_url
    db = store.connect(url)
    client = PoliteClient()
    try:
        report = collect(db, client, companies)
        now = datetime.now(UTC)
        out = {"boards": len(companies), "boards_ok": report.boards_ok, "boards_failed": report.boards_failed,
               "not_modified": report.not_modified, "new": report.new, "quarantined": report.quarantined,
               "requests": client.requests, **summary(db, now)}
        print(json.dumps(out, indent=2, default=str))
        return 0 if report.boards_ok else 1
    finally:
        client.close()
        db.close()
        if tmp:
            tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
