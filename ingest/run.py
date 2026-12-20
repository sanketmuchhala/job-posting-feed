"""`make ingest`: fetch every configured board, validate, dedupe and load the database.

Usage: python -m ingest.run [--config config/companies.yml] [--database-url URL] [--ats NAME] [--company SLUG]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx

from db import store
from ingest import state as collection_state
from ingest.base import BoardNotFound, Company, NotModified
from ingest.config import DEFAULT_PATH, load_companies
from ingest.dedupe import dedupe
from ingest.http import PoliteClient, RobotsDisallowed
from ingest.normalize import RecordRejected, normalize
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
    held_open: list[str] = field(default_factory=list)  # boards whose jobs were not closed this run
    deferred: list[str] = field(default_factory=list)  # boards not fetched: the run's time budget was spent
    not_modified: int = 0  # boards that answered 304 to a conditional GET


# A board that suddenly returns nothing, or a small fraction of what it had, is more likely an employer-side
# hiccup than a mass takedown. New jobs are still stored, but nothing on that board is closed this run.
# If the board looks the same on CONFIRM_RUNS consecutive runs (18 h at the 6-hourly cadence), the drop is
# taken as real and its missing jobs close normally. The nightly expiry check still expires 404/410 links.
SUSPECT_MIN_ACTIVE = 20
SUSPECT_RATIO = 0.2
CONFIRM_RUNS = 3
HELD = ("empty", "suspect_drop", "empty_confirmed", "suspect_drop_confirmed")


def close_guard(active_before: int, seen: int) -> str | None:
    if active_before > 0 and seen == 0:
        return "empty"
    if active_before >= SUSPECT_MIN_ACTIVE and seen < active_before * SUSPECT_RATIO:
        return "suspect_drop"
    return None


SLOW_SOURCES = ("workday",)  # many requests per board and rate-limited: run last, least recently fetched first


def run_order(db: store.DB, companies: list[Company]) -> list[Company]:
    """Documented-API boards first (tier A before tier B), then slow sources; within each group the least
    recently fetched board goes first, so a time budget that cuts a run short reaches different boards next
    time instead of starving the same ones."""
    last = {(a, s): r for a, s, r in db.query(
        "SELECT ats, company_slug, MAX(run_at) FROM ingest_log WHERE outcome IN ('ok', 'not_modified') "
        "GROUP BY ats, company_slug")}
    stale = lambda c: last.get((c.ats, c.slug)) or ""  # noqa: E731
    fast = sorted((c for c in companies if c.ats not in SLOW_SOURCES), key=lambda c: (c.tier != "A", stale(c)))
    slow = sorted((c for c in companies if c.ats in SLOW_SOURCES), key=stale)
    return fast + slow


def ingest(db: store.DB, client: PoliteClient, companies: list[Company],
           now: Callable[[], datetime] = lambda: datetime.now(UTC), budget_seconds: float | None = None,
           clock: Callable[[], float] = time.monotonic) -> IngestReport:
    run_at = stamp(now())
    report = IngestReport(run_at=run_at)
    started = clock()
    companies = run_order(db, companies)
    client.validators.update(store.load_validators(db))
    for ats in sorted({c.ats for c in companies}):
        src = SOURCES.get(ats)
        if src is None or not src.enabled or src.worker is None:
            why = src.note if src else "not an approved source"
            log.warning("skipping %s: %s", ats, why)
            report.skipped.append(ats)
            store.log_ingest(db, run_at, ats, "", "skipped", message=why)
    ok: set[tuple[str, str]] = set()
    for company in companies:
        if company.ats in report.skipped:
            continue
        if budget_seconds is not None and clock() - started >= budget_seconds:
            # Not fetched, so not in `ok`: none of its jobs can be closed this run.
            report.deferred.append(f"{company.ats}/{company.slug}")
            store.log_ingest(db, run_at, company.ats, company.slug, "deferred", message="run time budget spent")
            continue
        worker = SOURCES[company.ats].worker
        try:
            raw = worker.fetch(client, company, store.known_urls(db, company.ats, company.slug))
        except NotModified:
            # 304: the board is exactly as last fetched, so every posting on it was seen again this run.
            store.touch_board(db, company.ats, company.slug, run_at)
            report.boards_ok += 1
            report.not_modified += 1
            ok.add((company.ats, company.slug))
            store.log_ingest(db, run_at, company.ats, company.slug, "not_modified")
            continue
        except (BoardNotFound, RobotsDisallowed, httpx.HTTPError, ValueError) as exc:
            outcome = {BoardNotFound: "not_found", RobotsDisallowed: "robots_disallowed"}.get(type(exc), "error")
            report.boards_failed += 1
            store.log_ingest(db, run_at, company.ats, company.slug, outcome, message=repr(exc))
            log.warning("%s/%s %s: %s", company.ats, company.slug, outcome, exc)
            continue
        fetched_at = stamp(now())
        bad = 0
        jobs = []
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
        ((active_before,),) = db.query(
            "SELECT COUNT(DISTINCT j.id) FROM jobs j JOIN job_postings p ON p.job_id = j.id "
            "WHERE j.status = 'active' AND p.ats = ? AND p.company_slug = ?", (company.ats, company.slug))
        guard = close_guard(active_before, len(raw))
        confirmed = None
        if guard:
            recent = [o for (o,) in db.query(
                "SELECT outcome FROM ingest_log WHERE ats = ? AND company_slug = ? ORDER BY run_at DESC LIMIT ?",
                (company.ats, company.slug, CONFIRM_RUNS - 1))]
            if len(recent) == CONFIRM_RUNS - 1 and all(o in HELD for o in recent):
                log.warning("%s/%s %s confirmed on %d consecutive runs; closing its missing jobs",
                            company.ats, company.slug, guard, CONFIRM_RUNS)
                confirmed, guard = f"{guard}_confirmed", None
        if guard:
            report.held_open.append(f"{company.ats}/{company.slug}")
            log.warning("%s/%s %s: %d jobs now vs %d active; not closing any of its jobs this run",
                        company.ats, company.slug, guard, len(raw), active_before)
        else:
            ok.add((company.ats, company.slug))
        store.log_ingest(db, run_at, company.ats, company.slug, guard or confirmed or "ok", seen=len(raw),
                         quarantined=bad)
        # Stored per board, not once at the end: the time budget then covers inserting too (a run of
        # never-fetched boards once spent 11 minutes storing after the fetch budget had run out). A job that
        # is also on a board stored earlier in this run is found by store._find_existing, as across runs.
        counts = store.upsert_groups(db, dedupe(jobs), run_at)
        report.new += counts["new"]
        report.updated += counts["updated"]
        log.info("%s/%s: %d jobs, %d quarantined, %d new", company.ats, company.slug, len(raw), bad, counts["new"])
    store.save_validators(db, client.validators, run_at)
    report.closed = store.close_missing(db, ok, run_at, run_at)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ingest")
    ap.add_argument("--config", type=Path, default=DEFAULT_PATH)
    ap.add_argument("--database-url")
    ap.add_argument("--ats")
    ap.add_argument("--company")
    ap.add_argument("--budget-seconds", type=float, default=float(os.environ.get("INGEST_BUDGET_SECONDS") or 0) or None,
                    help="stop starting new boards after this long (default: env INGEST_BUDGET_SECONDS, else no limit)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    companies = [c for c in load_companies(args.config)
                 if (not args.ats or c.ats == args.ats) and (not args.company or c.slug == args.company)]
    db = store.connect(args.database_url)
    client = PoliteClient()
    try:
        collection_state.started(db)
        r = ingest(db, client, companies, budget_seconds=args.budget_seconds)
        collection_state.completed(db, r)
    except Exception:
        collection_state.failed(db)
        raise
    finally:
        client.close()
        db.close()
    print(f"boards ok {r.boards_ok}, failed {r.boards_failed}; fetched {r.fetched}, quarantined {r.quarantined} "
          f"{r.reasons or ''}; new {r.new}, updated {r.updated}, closed {r.closed}; "
          f"held open {r.held_open or 'none'}; skipped {r.skipped or 'none'}; "
          f"deferred {r.deferred or 'none'}; {client.requests} requests")
    return 0 if r.boards_ok or not companies else 1


if __name__ == "__main__":
    sys.exit(main())
