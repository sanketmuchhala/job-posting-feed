"""One scheduled pass, publishing freshness only after backfill/expiry complete."""
import argparse
import logging
import os
import time
from datetime import UTC, datetime

from db import store
from ingest import hn, lineage, state
from ingest.backfill import backfill_classify, backfill_enrich
from ingest.config import load_companies
from ingest.http import PoliteClient
from ingest.run import ingest
from refresh.expiry import refresh

log = logging.getLogger("collect")
POST_FETCH_ROWS = 6000


def collect(db, client, companies, check_expiry=False, budget_seconds=None):
    locked = False
    if db.dialect == 'postgres':
        ((locked,),) = db.query('SELECT pg_try_advisory_lock(?)', (62831427,))
        if not locked:
            raise RuntimeError('Another collector owns the database lock.')
    try:
        state.started(db)
        t0 = time.monotonic()
        report = ingest(db, client, companies, budget_seconds=budget_seconds)
        log.info("stage fetch: %.1fs (%s boards ok, %s new)", time.monotonic() - t0, report.boards_ok,
                 getattr(report, "new", "?"))
        if report.boards_ok:
            t = time.monotonic()
            backfill_classify(db)
            log.info("stage classify backfill: %.1fs", time.monotonic() - t)
            # Capped per run so a version bump (all ~18k jobs) spreads over a few runs instead of pushing one
            # past the runner's time limit. New jobs are enriched on insert.
            t = time.monotonic()
            backfill_enrich(db, max_rows=POST_FETCH_ROWS)
            log.info("stage enrich backfill: %.1fs", time.monotonic() - t)
            t = time.monotonic()
            log.info("stage lineage: %s in %.1fs", lineage.run(db, limit=POST_FETCH_ROWS), time.monotonic() - t)
            if check_expiry:
                refresh(db, client, limit=800)
            if any(c.ats == hn.ATS for c in companies):
                # External HN links: one of 24 hourly buckets per run, at most 1 request/s per host.
                now = datetime.now(UTC)
                slow = PoliteClient(min_interval=1.0)
                try:
                    hn.check_due(db, slow, now.hour, now.replace(microsecond=0).isoformat().replace("+00:00", "Z"))
                finally:
                    slow.close()
        state.completed(db, report)
        return report
    except Exception:
        state.failed(db)
        raise
    finally:
        if locked:
            db.query('SELECT pg_advisory_unlock(?)', (62831427,))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    db, client = store.connect(), PoliteClient()
    try:
        budget = float(os.environ.get('INGEST_BUDGET_SECONDS') or 0) or None
        report = collect(db, client, load_companies(), args.refresh, budget)
        print(f'Boards: {report.boards_ok} succeeded, {report.boards_failed} failed; '
              f'jobs: {report.new} new, {report.updated} updated, {report.closed} closed')
        return 0 if report.boards_ok else 1
    finally:
        client.close()
        db.close()


if __name__ == '__main__':
    raise SystemExit(main())
