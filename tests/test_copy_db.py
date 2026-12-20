"""db.copy_to_postgres: bootstrap copies row for row; --replace publishes a working copy atomically."""

import os
from datetime import timedelta

import pytest

from db.copy_to_postgres import copy, fingerprint
from db.store import DB, migrate
from ingest import state
from ingest.run import ingest
from tests.conftest import NOW
from tests.fakes import FakeWeb
from tests.test_workday import CO, routes

COLS = "id, first_seen_at, posted_at, category, salary_min, work_mode, apply_url, status"


def _source(path, n=12):
    src = DB(f"sqlite:///{path}")
    migrate(src)
    ingest(src, FakeWeb(routes(n)).client(), [CO], now=lambda: NOW)
    return src


def _same(a, b):
    assert sorted(a.query(f"SELECT {COLS} FROM jobs")) == sorted(b.query(f"SELECT {COLS} FROM jobs"))
    assert fingerprint(a) == fingerprint(b)


def _check(tmp_path, dst):
    src = _source(tmp_path / "src.db")
    counts = copy(src, dst)
    assert counts["jobs"] == 12 and counts["job_postings"] == 12
    _same(src, dst)
    with pytest.raises(SystemExit, match="refusing"):
        copy(src, dst)  # bootstrap never overwrites

    # publish: the working copy moves on (new run, state advanced) and replaces the target in one go
    ingest(src, FakeWeb(routes(14)).client(), [CO], now=lambda: NOW + timedelta(hours=6))
    state.started(src)
    state.completed(src, type("R", (), {"boards_ok": 1, "boards_failed": 0})())
    counts = copy(src, dst, replace=True)
    assert counts["jobs"] == 14
    _same(src, dst)
    assert dst.query("SELECT revision, health FROM collection_state") == [(1, "healthy")]

    # a broken (nearly empty) working copy must not wipe production
    tiny = _source(tmp_path / "tiny.db", n=2)
    with pytest.raises(SystemExit, match="refusing to replace"):
        copy(tiny, dst, replace=True)
    assert dst.query("SELECT COUNT(*) FROM jobs") == [(14,)]


def test_copy_and_publish_sqlite(tmp_path):
    _check(tmp_path, DB(f"sqlite:///{tmp_path / 'dst.db'}"))


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="needs TEST_POSTGRES_URL")
def test_copy_and_publish_postgres(tmp_path):
    dst = DB(os.environ["TEST_POSTGRES_URL"])
    migrate(dst)
    for t in ("job_locations", "classification_overrides", "job_postings", "quarantine", "ingest_log", "jobs"):
        dst.execute(f"DELETE FROM {t}")
    dst.commit()
    _check(tmp_path, dst)
