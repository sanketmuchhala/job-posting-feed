"""`make ingest`: fetch every configured board, validate, dedupe and load the database.

Usage: python -m ingest.run [--config config/companies.yml] [--database-url URL] [--ats NAME] [--company SLUG]
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx

from db import store
from ingest.base import BoardNotFound, Company
from ingest.config import DEFAULT_PATH, load_companies
from ingest.dedupe import dedupe
from ingest.http import PoliteClient, RobotsDisallowed
from ingest.normalize import Job, RecordRejected, normalize
from ingest.sources import SOURCES

log = logging.getLogger("ingest")


def stamp(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class IngestReport:
    run_at: str
    boards_ok: int = 0
    boards_failed: int = 0
    fetched: int = 0
    quarantined: int = 0
    new: int = 0
    updated: int = 0
    closed: int = 0
    skipped: list[str] = field(default_factory=list)
    reasons: dict[str, int] = field(default_factory=dict)


def ingest(db: store.DB, client: PoliteClient, companies: list[Company],
           now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> IngestReport:
    run_at = stamp(now())
    report = IngestReport(run_at=run_at)
    for ats in sorted({c.ats for c in companies}):
        src = SOURCES.get(ats)
        if src is None or not src.enabled or src.worker is None:
            why = src.note if src else "not an approved source"
            log.warning("skipping %s: %s", ats, why)
            report.skipped.append(ats)
            store.log_ingest(db, run_at, ats, "", "skipped", message=why)
    jobs: list[Job] = []
    ok: set[tuple[str, str]] = set()
    for company in companies:
        if company.ats in report.skipped:
            continue
        worker = SOURCES[company.ats].worker
        try:
            raw = worker.fetch(client, company, store.known_urls(db, company.ats, company.slug))
        except (BoardNotFound, RobotsDisallowed, httpx.HTTPError, ValueError) as exc:
            outcome = {BoardNotFound: "not_found", RobotsDisallowed: "robots_disallowed"}.get(type(exc), "error")
            report.boards_failed += 1
            store.log_ingest(db, run_at, company.ats, company.slug, outcome, message=repr(exc))
            log.warning("%s/%s %s: %s", company.ats, company.slug, outcome, exc)
            continue
        fetched_at = stamp(now())
        bad = 0
        for record in raw:
            try:
                jobs.append(normalize(record, ats=company.ats, company_slug=company.slug, fetched_at=fetched_at))
            except RecordRejected as exc:
                bad += 1
                reason = str(exc).split(":")[0]
                report.reasons[reason] = report.reasons.get(reason, 0) + 1
                store.quarantine(db, company.ats, company.slug, record, str(exc), run_at)
        report.boards_ok += 1
        report.fetched += len(raw)
        report.quarantined += bad
        ok.add((company.ats, company.slug))
        store.log_ingest(db, run_at, company.ats, company.slug, "ok", seen=len(raw), quarantined=bad)
        log.info("%s/%s: %d jobs, %d quarantined", company.ats, company.slug, len(raw), bad)
    counts = store.upsert_groups(db, dedupe(jobs), run_at)
    report.new, report.updated = counts["new"], counts["updated"]
    report.closed = store.close_missing(db, ok, run_at, run_at)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ingest")
    ap.add_argument("--config", type=Path, default=DEFAULT_PATH)
    ap.add_argument("--database-url")
    ap.add_argument("--ats")
    ap.add_argument("--company")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    companies = [c for c in load_companies(args.config)
                 if (not args.ats or c.ats == args.ats) and (not args.company or c.slug == args.company)]
    db = store.connect(args.database_url)
    client = PoliteClient()
    try:
        r = ingest(db, client, companies)
    finally:
        client.close()
        db.close()
    print(f"boards ok {r.boards_ok}, failed {r.boards_failed}; fetched {r.fetched}, quarantined {r.quarantined} "
          f"{r.reasons or ''}; new {r.new}, updated {r.updated}, closed {r.closed}; "
          f"skipped {r.skipped or 'none'}; {client.requests} requests")
    return 0 if r.boards_ok or not companies else 1


if __name__ == "__main__":
    sys.exit(main())
