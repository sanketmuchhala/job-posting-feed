"""Railway side, started next to the API in the same service (as rtx-tracker runs its checker):

    python -m ingest.railway_loop &  exec gunicorn api.app:app ...

- keeps the database the API reads (SERVE_DB, default data/serve.db) at the newest stored copy: on start
  and whenever the "data" release has a newer main database (checked every REFRESH_SECONDS)
- runs a collection cycle (ingest/cycle.py, source "railway") at COLLECT_HOURS_UTC, minute COLLECT_MINUTE
  or later, once per slot. GitHub Actions collects at 03/09/15/21 UTC; Railway's default 00/06/12/18 sits
  in between, so data is refreshed every 3 hours from two different networks.
- needs JOBBOARD_GITHUB_TOKEN to store results; without it, it only serves (and says so in the log).

The served file is replaced atomically (os.replace), so API requests see either the old or the new copy.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

from db import store
from db.pack import unpack
from ingest.cycle import run_cycle
from ingest.github_store import GitHubStore, newest

log = logging.getLogger("railway")


def _env_hours(value: str) -> set[int]:
    return {int(h) for h in value.split(",") if h.strip().isdigit() and 0 <= int(h) < 24}


class Loop:
    def __init__(self, gh: GitHubStore, workdir: Path, serve: Path, hours: set[int], minute: int,
                 refresh_seconds: int, budget: float | None, now=lambda: datetime.now(UTC)):
        self.gh, self.workdir, self.serve = gh, workdir, serve
        self.hours, self.minute, self.refresh_seconds, self.budget, self.now = hours, minute, refresh_seconds, \
            budget, now
        self.served: str | None = None
        self.done_slots: set[str] = set()
        self.last_refresh = float("-inf")  # refresh on the first tick: serve data right after start

    def _swap_in(self, db: Path, name: str) -> None:
        tmp = self.serve.with_suffix(".incoming")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(db, tmp)  # same filesystem as the served file, so the replace below is atomic
        os.replace(tmp, self.serve)
        self.served = name
        log.info("serving %s", name)

    def refresh_served(self) -> None:
        latest = newest(self.gh.assets(), "main")
        if latest is None or latest.name == self.served:
            return
        packed = self.gh.download(latest, self.workdir / "serve" / latest.name)
        fresh = self.workdir / "serve" / "fresh.db"
        unpack(packed, fresh)
        packed.unlink(missing_ok=True)
        # The API never migrates the database it serves, but this file is a local copy that is never uploaded:
        # bring it to the code's schema (additive migrations), so a deploy with a new migration keeps serving
        # instead of answering 503 until the next collection stores a migrated database.
        served = store.connect(f"sqlite:///{fresh}")
        served.close()
        self._swap_in(fresh, latest.name)

    def due_slot(self) -> str | None:
        t = self.now()
        if t.hour not in self.hours or t.minute < self.minute:
            return None
        slot = t.strftime("%Y-%m-%dT%H")
        return None if slot in self.done_slots else slot

    def tick(self, mono: float) -> None:
        slot = self.due_slot()
        if slot and self.gh.token:
            self.done_slots.add(slot)
            result = run_cycle(self.gh, self.workdir, "railway", budget=self.budget, all_boards=True)
            log.info("railway cycle %s: %s", result.outcome, result.row)
            if result.outcome == "stored" and result.main_db:
                self._swap_in(result.main_db, result.stored_as)
        elif slot:
            self.done_slots.add(slot)
            log.warning("JOBBOARD_GITHUB_TOKEN is not set: skipping the %s collection (serving only)", slot)
        if mono - self.last_refresh >= self.refresh_seconds:
            self.last_refresh = mono
            self.refresh_served()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    url = os.environ.get("DATABASE_URL", "sqlite:///data/serve.db")
    serve = Path(os.environ.get("SERVE_DB") or url.removeprefix("sqlite:///"))
    loop = Loop(GitHubStore(), Path(os.environ.get("WORKDIR", "data")), serve,
                _env_hours(os.environ.get("COLLECT_HOURS_UTC", "0,6,12,18")),
                int(os.environ.get("COLLECT_MINUTE", "23")), int(os.environ.get("REFRESH_SECONDS", "600")),
                float(os.environ.get("INGEST_BUDGET_SECONDS") or 0) or None)
    log.info("railway loop: collections at %s UTC, token %s", sorted(loop.hours),
             "set" if loop.gh.token else "MISSING (serving only)")
    while True:
        try:
            loop.tick(time.monotonic())
        except Exception:
            log.exception("railway loop tick failed; retrying in a minute")
        time.sleep(60)


if __name__ == "__main__":
    raise SystemExit(main())
