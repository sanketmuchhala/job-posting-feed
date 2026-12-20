"""Long-running service for docker-compose: ingest every INGEST_EVERY_HOURS, refresh nightly at
REFRESH_HOUR_UTC, and re-export the public feed after each pass."""

from __future__ import annotations

import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from db import store
from ingest.config import load_companies
from ingest.export import export
from ingest.http import PoliteClient
from ingest.run import ingest
from refresh.expiry import refresh

log = logging.getLogger("service")


def run_once(do_refresh: bool) -> None:
    db = store.connect()
    client = PoliteClient()
    try:
        r = ingest(db, client, load_companies())
        log.info("ingest: new %d, updated %d, closed %d, quarantined %d", r.new, r.updated, r.closed, r.quarantined)
        if do_refresh:
            rr = refresh(db, client)
            log.info("refresh: checked %d, expired %d", rr.checked, rr.expired)
        export(db, Path(os.environ.get("EXPORT_DIR", "public")))
    finally:
        client.close()
        db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    every = float(os.environ.get("INGEST_EVERY_HOURS", "6")) * 3600
    refresh_hour = int(os.environ.get("REFRESH_HOUR_UTC", "3"))
    last_refresh_day = None
    while True:
        now = datetime.now(UTC)
        due = now.hour >= refresh_hour and last_refresh_day != now.date()
        try:
            run_once(due)
            if due:
                last_refresh_day = now.date()
        except Exception:  # keep the service alive; the next pass retries
            log.exception("pass failed")
        time.sleep(every)


if __name__ == "__main__":
    main()
