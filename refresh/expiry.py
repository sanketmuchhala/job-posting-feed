"""Nightly expiry check: re-GET each active job's apply_url. 404 or 410 marks it expired,
which drops it from the feed (export only publishes status 'active').

Anything short of a clear "gone" (403, 429, 5xx, timeouts, robots.txt disallow) leaves the job
as it is and records what happened, so a flaky site never removes live jobs. Jobs checked
longest ago go first; --limit bounds one night's work.

Usage: python -m refresh.expiry [--database-url URL] [--limit N]
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx

from db import store
from ingest.http import PoliteClient, RobotsDisallowed

log = logging.getLogger("refresh")
Verdict = Literal["expired", "alive", "unknown"]


def verdict(status: int | None, final_url: str = "") -> Verdict:
    if status in (404, 410):
        return "expired"
    if status is not None and 200 <= status < 300:
        parts = urlsplit(final_url)
        host = parts.hostname or ""
        # Closed Greenhouse and Lever postings redirect back to the board index.
        if host.endswith("greenhouse.io") and parse_qs(parts.query).get("error") == ["true"]:
            return "expired"
        return "alive"
    return "unknown"


@dataclass
class RefreshReport:
    checked: int = 0
    alive: int = 0
    expired: int = 0
    unknown: int = 0


def refresh(db: store.DB, client: PoliteClient, limit: int | None = None,
            now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> RefreshReport:
    rows = db.query("SELECT id, apply_url FROM jobs WHERE status = 'active' "
                    "ORDER BY CASE WHEN last_checked_at IS NULL THEN 0 ELSE 1 END, last_checked_at, id")
    report = RefreshReport()
    for jid, url in rows[:limit] if limit else rows:
        ts = now().astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        status, final = None, url
        try:
            resp = client.get(url, accept="text/html")
            status, final = resp.status_code, str(resp.url)
        except RobotsDisallowed:
            log.info("robots.txt disallows checking %s", url)
        except httpx.HTTPError as exc:
            log.info("check failed for %s: %r", url, exc)
        v = verdict(status, final)
        report.checked += 1
        setattr(report, v, getattr(report, v) + 1)
        if v == "expired":
            db.execute("UPDATE jobs SET status = 'expired', status_changed_at = ?, last_checked_at = ?, "
                       "last_check_status = ? WHERE id = ?", (ts, ts, status, jid))
        else:
            db.execute("UPDATE jobs SET last_checked_at = ?, last_check_status = ? WHERE id = ?", (ts, status, jid))
        db.commit()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="refresh")
    ap.add_argument("--database-url")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db = store.connect(args.database_url)
    client = PoliteClient()
    try:
        r = refresh(db, client, args.limit)
    finally:
        client.close()
        db.close()
    print(f"checked {r.checked}: alive {r.alive}, expired {r.expired}, unknown {r.unknown}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
