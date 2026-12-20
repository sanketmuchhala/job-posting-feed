"""db.copy_to_postgres: copies every table row for row and refuses a non-empty target."""

import os

import pytest

from db.copy_to_postgres import copy, fingerprint
from db.store import DB, migrate
from ingest.run import ingest
from tests.conftest import NOW
from tests.fakes import FakeWeb
from tests.test_workday import CO, routes


def _source(tmp_path):
    src = DB(f"sqlite:///{tmp_path / 'src.db'}")
    migrate(src)
    ingest(src, FakeWeb(routes(12)).client(), [CO], now=lambda: NOW)
    return src


def _check(src, dst):
    counts = copy(src, dst)
    assert counts["jobs"] == 12 and counts["job_postings"] == 12
    assert fingerprint(src) == fingerprint(dst)
    cols = "id, first_seen_at, posted_at, category, salary_min, work_mode, apply_url"
    assert sorted(src.query(f"SELECT {cols} FROM jobs")) == sorted(dst.query(f"SELECT {cols} FROM jobs"))
    with pytest.raises(SystemExit, match="refusing"):
        copy(src, dst)


def test_copy_to_empty_sqlite(tmp_path):
    _check(_source(tmp_path), DB(f"sqlite:///{tmp_path / 'dst.db'}"))


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="needs TEST_POSTGRES_URL")
def test_copy_to_postgres(tmp_path):
    dst = DB(os.environ["TEST_POSTGRES_URL"])
    migrate(dst)
    for t in ("job_locations", "classification_overrides", "job_postings", "quarantine", "ingest_log", "jobs"):
        dst.execute(f"DELETE FROM {t}")
    dst.commit()
    _check(_source(tmp_path), dst)
