"""The same end-to-end flow on real Postgres. Runs only when TEST_POSTGRES_URL points at an empty
scratch database, e.g. TEST_POSTGRES_URL=postgresql://localhost:55432/jobs_test uv run pytest."""

import os
from datetime import timedelta

import pytest

from db import store
from ingest.run import ingest
from ingest.url_validator import is_direct
from refresh.expiry import refresh
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes
from tests.test_ingest import COMPANIES

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_POSTGRES_URL to run against Postgres")


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.undo()  # the socket guard would block the local Postgres connection
    db = store.DB(URL)
    for table in ("job_locations", "classification_overrides", "job_postings", "quarantine", "ingest_log", "jobs",
                  "collection_state", "http_cache", "schema_migrations"):
        db.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    db.commit()
    store.migrate(db)
    yield db
    db.close()


def test_postgres_round_trip(pg):
    assert pg.query("SELECT COUNT(*) FROM jobs") == [(0,)]
    r = ingest(pg, FakeWeb(ats_routes()).client(), COMPANIES, now=lambda: NOW)
    assert r.quarantined == 3 and r.new > 0
    rows = pg.query("SELECT company_slug, apply_url FROM jobs")
    assert all(is_direct(u, s) for s, u in rows)
    r2 = ingest(pg, FakeWeb(ats_routes()).client(), COMPANIES, now=lambda: NOW + timedelta(hours=1))
    assert r2.new == 0
    assert pg.query("SELECT COUNT(*) FROM jobs WHERE classification_status = 'pending' OR enrich_version IS NULL") == [
        (0,)]
    assert pg.query("SELECT COUNT(*) FROM jobs j WHERE search_tsv @@ plainto_tsquery('english', 'engineer')")[0][0] > 0
    import psycopg
    with pytest.raises(psycopg.errors.CheckViolation):
        pg.execute("UPDATE jobs SET apply_url = 'http://x.example' WHERE ats = 'ashby'")
    pg.conn.rollback()
    web = FakeWeb()
    rep = refresh(pg, web.client(), now=lambda: NOW)  # every URL 404s on the empty fake web
    assert rep.expired == len(rows)
    assert pg.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'") == [(0,)]
