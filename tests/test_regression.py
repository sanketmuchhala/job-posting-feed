"""Regression gates for the CS platform work: URL gate fixtures (ingest and API), dedupe and enrichment
idempotency, overrides surviving refresh, expiry and close safety. Jobs here are synthetic test data."""

import copy
import json
import sqlite3
from datetime import timedelta

import pytest

from api.params import parse
from api.query import search
from db.classification import set_override
from ingest.backfill import backfill_enrich
from ingest.base import Company
from ingest.run import close_guard, ingest
from ingest.url_validator import UrlRejected, classify_url, is_direct
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes, load

# The URL fixtures from the brief, plus lookalike and redirect variants.
BAD_URLS = [
    "https://www.indeed.com/viewjob?jk=1",
    "https://www.linkedin.com/jobs/view/1",
    "https://www.ziprecruiter.com/c/Acme/Job/Engineer/-in-Remote?jid=1",
    "https://example.com/redirect?url=https://boards.greenhouse.io/acme/jobs/1",
    "https://example.com/out?u=https%3A%2F%2Fboards.greenhouse.io%2Facme%2Fjobs%2F1",
    "https://acme.example/careers?next=//evil.example/apply",
    "https://boards.greenhouse.io.example.com/acme/jobs/1",
    "https://jobs.lever.co.evil.example/acme/1",
    "https://indeed.com-jobs.example/viewjob?jk=1",
    "https://bit.ly/3abcd",
    "javascript:alert(1)",
    "https://boards.greenhouse.io@evil.example/acme/jobs/1",
    "http://boards.greenhouse.io/acme/jobs/1",
    "data:text/html,<script>alert(1)</script>",
]
GOOD_URLS = [
    "https://boards.greenhouse.io/acme/jobs/1",
    "https://job-boards.greenhouse.io/acme/jobs/1",
    "https://jobs.lever.co/acme/1",
    "https://jobs.ashbyhq.com/acme/1",
    "https://careers.acme.example/jobs/1?gh_jid=1",
    "https://acme.example/careers/1?source=linkedin",          # a plain value is not a redirect target
    "https://greenhouse-io-fans.example/jobs/1",                # brand text, but not as a domain label
]


@pytest.mark.parametrize("url", BAD_URLS)
def test_url_gate_rejects_brief_fixtures(url):
    with pytest.raises(UrlRejected):
        classify_url(url, "acme")
    assert not is_direct(url, "acme")


@pytest.mark.parametrize("url", GOOD_URLS)
def test_url_gate_still_accepts_direct_pages(url):
    assert is_direct(url, "acme")


def greenhouse_with(urls):
    base = load("greenhouse_acme.json")["jobs"][0]
    jobs = []
    for i, u in enumerate(urls):
        j = copy.deepcopy(base)
        j["id"] = 9000 + i
        j["title"] = f"Backend Engineer {i}"
        j["absolute_url"] = u
        jobs.append(j)
    return {"jobs": jobs}


def test_bad_urls_are_quarantined_at_ingest_never_stored(db):
    routes = ats_routes()
    routes["boards-api.greenhouse.io/v1/boards/acme/jobs"] = greenhouse_with(BAD_URLS + GOOD_URLS[:1])
    report = ingest(db, FakeWeb(routes).client(), [Company("greenhouse", "acme", "Acme")], now=lambda: NOW)
    assert report.quarantined == len(BAD_URLS)
    stored = [u for (u,) in db.query("SELECT apply_url FROM jobs")]
    assert stored == ["https://boards.greenhouse.io/acme/jobs/1"]
    assert db.query("SELECT COUNT(*) FROM quarantine") == [(len(BAD_URLS),)]


def test_api_withholds_rows_that_fail_the_gate(db):
    ingest(db, FakeWeb(ats_routes()).client(), [Company("lever", "acme", "Acme")], now=lambda: NOW)
    (jid,) = db.query("SELECT id FROM jobs ORDER BY id LIMIT 1")[0]
    lookalike = "https://boards.greenhouse.io.example.com/acme/jobs/1"
    db.execute("UPDATE jobs SET apply_url = ? WHERE id = ?", (lookalike, jid))
    db.commit()
    body = search(db, parse("status=all&page_size=100"), now=NOW)
    assert jid not in {r["id"] for r in body["results"]}
    assert body["meta"]["withheld"] == 1
    assert all(is_direct(r["apply_url"], r["company_slug"]) for r in body["results"])


def test_schema_refuses_non_https_urls(db):
    ingest(db, FakeWeb(ats_routes()).client(), [Company("lever", "acme", "Acme")], now=lambda: NOW)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE jobs SET apply_url = 'javascript:alert(1)'")


def snapshot(db):
    return db.query("SELECT id, apply_url, posted_at, first_seen_at, category, subcategory, seniority, work_mode, "
                    "salary_min, salary_max, salary_currency, visa_sponsorship, classification_status FROM jobs "
                    "ORDER BY id")


def test_reingest_is_idempotent_ids_urls_and_enrichment(db):
    companies = [Company("greenhouse", "acme", "Acme"), Company("lever", "acme", "Acme"),
                 Company("ashby", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    first = snapshot(db)
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW + timedelta(hours=6))
    assert snapshot(db) == first
    n, _, _ = backfill_enrich(db, after="", batch=100, dry_run=False)
    assert n == 0  # nothing stale: enrichment already current
    assert db.query("SELECT COUNT(*) FROM jobs WHERE classification_status = 'pending' OR enrich_version IS NULL") \
        == [(0,)]


def test_override_survives_reingest(db):
    companies = [Company("lever", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    (jid,) = db.query("SELECT id FROM jobs ORDER BY id LIMIT 1")[0]
    set_override(db, jid, status="classified", subcategory="data-engineer", note="test", now="2027-01-01T00:00:00Z")
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW + timedelta(hours=6))
    row = db.query("SELECT category, subcategory, classification_source, classification_confidence FROM jobs "
                   "WHERE id = ?", (jid,))
    assert row == [("data", "data-engineer", "override", 1.0)]


def test_posted_at_is_preserved_when_a_board_drops_it(db):
    companies = [Company("greenhouse", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    before = dict(db.query("SELECT p.external_id, j.posted_at FROM job_postings p JOIN jobs j ON j.id = p.job_id"))
    routes = ats_routes()
    data = json.loads(json.dumps(routes["boards-api.greenhouse.io/v1/boards/acme/jobs"]))
    for j in data["jobs"]:
        j.pop("first_published", None)
    routes["boards-api.greenhouse.io/v1/boards/acme/jobs"] = data
    ingest(db, FakeWeb(routes).client(), companies, now=lambda: NOW + timedelta(hours=6))
    after = dict(db.query("SELECT p.external_id, j.posted_at FROM job_postings p JOIN jobs j ON j.id = p.job_id"))
    assert {k: v for k, v in after.items() if k in before} == before


def test_empty_board_does_not_mass_close(db):
    companies = [Company("greenhouse", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    active = db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")[0][0]
    assert active > 0
    routes = ats_routes()
    routes["boards-api.greenhouse.io/v1/boards/acme/jobs"] = {"jobs": []}
    report = ingest(db, FakeWeb(routes).client(), companies, now=lambda: NOW + timedelta(hours=6))
    assert report.closed == 0 and report.held_open == ["greenhouse/acme"]
    assert db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'") == [(active,)]
    assert db.query("SELECT outcome FROM ingest_log ORDER BY rowid DESC LIMIT 1") == [("empty",)]


def test_failed_board_does_not_close(db):
    companies = [Company("greenhouse", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    active = db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")[0][0]
    routes = ats_routes()
    routes["boards-api.greenhouse.io/v1/boards/acme/jobs"] = (503, {"error": "down"})
    report = ingest(db, FakeWeb(routes).client(), companies, now=lambda: NOW + timedelta(hours=6))
    assert report.closed == 0 and report.boards_failed == 1
    assert db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'") == [(active,)]


def test_close_guard_thresholds():
    assert close_guard(0, 0) is None            # new or already-empty board
    assert close_guard(5, 0) == "empty"
    assert close_guard(100, 19) == "suspect_drop"
    assert close_guard(100, 20) is None         # normal churn still closes removed jobs
    assert close_guard(10, 1) is None           # small boards: one removal is believable


def test_board_that_stays_empty_closes_after_confirmation(db):
    companies = [Company("greenhouse", "acme", "Acme")]
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    routes = ats_routes()
    routes["boards-api.greenhouse.io/v1/boards/acme/jobs"] = {"jobs": []}
    closed = [ingest(db, FakeWeb(routes).client(), companies, now=lambda h=h: NOW + timedelta(hours=h)).closed
              for h in (6, 12, 18, 24)]
    assert closed[:3] == [0, 0, 0] and closed[3] > 0  # confirmed on run 3 (first miss), closed on run 4
    assert db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'") == [(0,)]


def test_a_good_run_resets_the_confirmation(db):
    companies = [Company("greenhouse", "acme", "Acme")]
    empty = ats_routes()
    empty["boards-api.greenhouse.io/v1/boards/acme/jobs"] = {"jobs": []}
    ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW)
    for h, routes in ((6, empty), (12, ats_routes()), (18, empty), (24, empty)):
        report = ingest(db, FakeWeb(routes).client(), companies, now=lambda h=h: NOW + timedelta(hours=h))
        assert report.closed == 0
