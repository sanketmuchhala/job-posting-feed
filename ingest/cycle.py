"""One full collection cycle against the GitHub store. GitHub Actions and Railway both run exactly this.

    uv run python -m ingest.cycle --source github [--refresh] [--workdir data]

1. download the newest main and archive databases from the "data" release and unpack them
2. collect (ingest, classify, enrich, optional expiry) into the local main copy
3. move old closed jobs to the archive (db/archive.py)
4. if another scraper stored a newer copy meanwhile, stop: its copy wins, nothing is uploaded ("superseded")
5. pack (with the shrink guard), upload under new names, prune old copies
6. append a row to data/history/YYYY-MM-DD.csv in the repository; trigger jobboard.yml to rebuild Pages

A failure at any step uploads nothing; the stored copies stay as they were.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from db import store
from db.archive import archive
from db.pack import pack, unpack
from ingest import roster
from ingest.collect import collect
from ingest.config import load_companies
from ingest.github_store import GitHubStore, newest
from ingest.http import PoliteClient

log = logging.getLogger("cycle")

KEEP = {"main": 8, "archive": 4}
HISTORY_FIELDS = ["run_at", "source", "outcome", "boards_ok", "boards_failed", "deferred", "jobs_new",
                  "jobs_updated", "jobs_closed", "active_jobs", "archived_jobs", "stored_as", "seconds", "note"]


@dataclass
class CycleResult:
    outcome: str  # stored | superseded | failed
    main_db: Path | None
    stored_as: str = ""
    row: dict | None = None


def _count(path: Path, sql: str) -> int:
    db = store.DB(f"sqlite:///{path}")
    try:
        return db.query(sql)[0][0]
    finally:
        db.close()


def run_cycle(gh: GitHubStore, workdir: Path, source: str, refresh: bool = False, budget: float | None = None,
              companies=None, client: PoliteClient | None = None, now=lambda: datetime.now(UTC),
              all_boards: bool = False,
              publish: bool = True) -> CycleResult:
    started, run_at = time.monotonic(), now().strftime("%Y-%m-%dT%H:%M:%SZ")
    work = workdir / "cycle"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    row = {"run_at": run_at, "source": source, "outcome": "failed"}

    def finish(outcome: str, main_db: Path | None = None, stored_as: str = "", note: str = "") -> CycleResult:
        row.update(outcome=outcome, stored_as=stored_as, note=note[:200],
                   seconds=round(time.monotonic() - started))
        try:
            gh.append_csv(f"data/history/{run_at[:10]}.csv", HISTORY_FIELDS, row,
                          f"history: {source} collection {outcome} {run_at}")
        except Exception as exc:  # history is a log; never fail the run over it
            log.warning("could not commit run history: %s", exc)
        return CycleResult(outcome, main_db, stored_as, row)

    try:
        assets = gh.assets()
        start_main, start_arc = newest(assets, "main"), newest(assets, "archive")
        if start_main is None:
            raise RuntimeError("no stored main database in the data release; refusing to start empty")
        main_db, arc_db = work / "main.db", work / "archive.db"
        mark = time.monotonic()

        def stage(name: str) -> None:
            nonlocal mark
            log.info("stage %s: %.1fs", name, time.monotonic() - mark)
            mark = time.monotonic()

        unpack(gh.download(start_main, work / start_main.name), main_db)
        baseline_main = work / "baseline-main.db"
        shutil.copyfile(main_db, baseline_main)
        baseline_arc = None
        if start_arc is not None:
            unpack(gh.download(start_arc, work / start_arc.name), arc_db)
            baseline_arc = work / "baseline-archive.db"
            shutil.copyfile(arc_db, baseline_arc)
        stage("download + unpack")

        db = store.connect(f"sqlite:///{main_db}")
        own_client = client is None
        client = client or PoliteClient()
        try:
            if companies is None:
                # Hourly runs fetch tier A plus that hour's quarter of tier B (ingest.roster.due);
                # all_boards (Railway, every 6 h) fetches every board.
                companies = roster.due(load_companies(), None if all_boards else now().hour)
            report = collect(db, client, companies, refresh, budget)
        finally:
            db.close()
            if own_client:
                client.close()
        row.update(boards_ok=report.boards_ok, boards_failed=report.boards_failed,
                   deferred=len(report.deferred), jobs_new=report.new, jobs_updated=report.updated,
                   jobs_closed=report.closed)
        if not report.boards_ok:
            return finish("failed", note="no board could be fetched")
        stage("collect")
        moved = archive(str(main_db), str(arc_db))
        stage("archive")
        row.update(archived_jobs=moved.moved.get("jobs", 0),
                   active_jobs=_count(main_db, "SELECT COUNT(*) FROM jobs WHERE status = 'active'"))

        latest = newest(gh.assets(), "main")
        if latest is not None and latest.name != start_main.name:
            return finish("superseded", note=f"{latest.name} was stored by the other scraper during this run")

        stamp = now().strftime("%Y%m%dT%H%MZ")
        out_main, out_arc = work / f"main-{stamp}.db.xz", work / f"archive-{stamp}.db.xz"
        pack(main_db, out_main, baseline_main)
        pack(arc_db, out_arc, baseline_arc)
        stage("pack")
        gh.upload(out_main)
        gh.upload(out_arc)
        stage("upload")
        for prefix, keep in KEEP.items():
            gh.prune(prefix, keep)
        if publish:
            try:
                gh.dispatch("jobboard.yml")
            except Exception as exc:
                log.warning("could not trigger jobboard.yml: %s", exc)
        return finish("stored", main_db, out_main.name)
    except Exception as exc:
        log.exception("cycle failed")
        return finish("failed", note=f"{type(exc).__name__}: {exc}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ingest.cycle")
    ap.add_argument("--source", required=True, help="github or railway (recorded in the run history)")
    ap.add_argument("--workdir", type=Path, default=Path("data"))
    ap.add_argument("--refresh", action="store_true", help="also run the expiry check")
    ap.add_argument("--all-boards", action="store_true", help="fetch every board, not just this hour's shard")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    budget = float(os.environ.get("INGEST_BUDGET_SECONDS") or 0) or None
    r = run_cycle(GitHubStore(), a.workdir, a.source, a.refresh, budget, all_boards=a.all_boards)
    print(f"cycle {r.outcome}: {r.row}")
    return 0 if r.outcome in ("stored", "superseded") else 1


if __name__ == "__main__":
    sys.exit(main())
