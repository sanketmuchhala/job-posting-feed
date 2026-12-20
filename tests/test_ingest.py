"""End to end against fake APIs: DB starts empty, fills only from the configured ATS boards,
every stored apply_url passes the gate, planted aggregator URLs are quarantined."""

from datetime import timedelta

from db import store
from ingest.base import Company
from ingest.run import ingest
from ingest.url_validator import is_direct
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes

COMPANIES = [
    Company("greenhouse", "acme", "Acme"),
    Company("lever", "acme", "Acme"),
    Company("ashby", "acme", "Acme"),
    Company("smartrecruiters", "AcmeCo", "Acme"),
    Company("remotive", "acme", "Acme"),
]


def run(db, web, now=NOW, companies=COMPANIES):
    return ingest(db, web.client(), companies, now=lambda: now)


def test_empty_db_fills_only_from_ats_and_every_url_is_direct(db):
    assert db.query("SELECT COUNT(*) FROM jobs") == [(0,)]
    report = run(db, FakeWeb(ats_routes()))
    assert report.skipped == ["remotive", "smartrecruiters"] and report.boards_ok == 3
    rows = db.query("SELECT ats, company_slug, apply_url, status FROM jobs ORDER BY id")
    assert rows and all(is_direct(url, slug) for _, slug, url, _ in rows)
    assert {r[0] for r in rows} <= {"greenhouse", "lever", "ashby", "smartrecruiters"}
    urls = {r[2] for r in rows}
    assert not any("jobright" in u or "bit.ly" in u or "remoteok" in u or "othercorp" in u for u in urls)


def test_planted_aggregator_urls_are_quarantined(db):
    report = run(db, FakeWeb(ats_routes()))
    q = db.query("SELECT ats, external_id, reason FROM quarantine ORDER BY ats, external_id")
    assert ("greenhouse", "1003") in {(a, e) for a, e, _ in q}  # jobright.ai
    assert ("greenhouse", "1004") in {(a, e) for a, e, _ in q}  # bit.ly
    assert ("lever", "aa-12") in {(a, e) for a, e, _ in q}  # another company's Lever page
    assert report.quarantined == 3
    assert db.query("SELECT COUNT(*) FROM jobs WHERE external_id IN ('1003', '1004', 'aa-12')") == [(0,)]


def test_cross_ats_duplicate_is_merged_once_with_employer_url(db):
    run(db, FakeWeb(ats_routes()))
    rows = db.query("SELECT id, apply_url FROM jobs WHERE title_norm = 'software engineer new grad'")
    assert len(rows) == 1 and rows[0][1] == "https://acme.example/careers/1001?gh_jid=1001"
    assert len(db.query("SELECT * FROM job_postings WHERE job_id = ?", (rows[0][0],))) == 2


def test_rerun_is_idempotent_and_closes_removed_jobs(db):
    run(db, FakeWeb(ats_routes()))
    before = db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")[0][0]
    report = run(db, FakeWeb(ats_routes()), now=NOW + timedelta(hours=6))
    assert report.new == 0 and report.closed == 0
    assert db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")[0][0] == before
    routes = ats_routes()
    routes["api.ashbyhq.com/posting-api/job-board/acme"] = {"jobs": []}
    # An emptied board is held open until it stays empty on 3 consecutive runs (see ingest.run.close_guard);
    # before that rule this closed on the first empty run.
    for hours in (12, 18):
        report = run(db, FakeWeb(routes), now=NOW + timedelta(hours=hours))
        assert report.closed == 0 and report.held_open == ["ashby/acme"]
    # Confirmed on the 3rd run: that counts as the job's first clean miss. Closing needs two (store.close_missing).
    report = run(db, FakeWeb(routes), now=NOW + timedelta(hours=24))
    assert report.closed == 0
    report = run(db, FakeWeb(routes), now=NOW + timedelta(hours=30))
    assert report.closed == 1
    assert db.query("SELECT status FROM jobs WHERE ats = 'ashby'") == [("closed",)]


def test_failed_board_keeps_its_jobs(db):
    run(db, FakeWeb(ats_routes()))
    routes = ats_routes()
    routes["api.ashbyhq.com/posting-api/job-board/acme"] = (500, {"error": "down"})
    report = run(db, FakeWeb(routes), now=NOW + timedelta(hours=6))
    assert report.boards_failed == 1 and report.closed == 0
    assert db.query("SELECT status FROM jobs WHERE ats = 'ashby'") == [("active",)]


def test_apply_url_not_null_and_https_enforced_by_schema(db):
    import sqlite3

    import pytest

    for url in (None, "http://acme.example/x"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO jobs (id, ats, company_slug, external_id, title, company, apply_url, "
                "apply_url_kind, fetched_at, first_seen_at, last_seen_at, title_norm, company_norm, "
                "location_norm) VALUES ('x', 'g', 's', 'e', 't', 'c', ?, 'employer', 'n', 'n', 'n', 't', 'c', '')",
                (url,),
            )
    assert store.migrate(db) == []  # already applied
