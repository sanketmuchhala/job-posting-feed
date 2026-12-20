"""Workday worker against a fake career-site endpoint (synthetic jobs written for these tests)."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from ingest import workday
from ingest.base import BoardNotFound, Company
from ingest.http import RobotsDisallowed
from ingest.run import ingest
from ingest.url_validator import is_direct
from tests.conftest import NOW
from tests.fakes import FakeWeb

HOST = "acme.wd5.myworkdayjobs.com"
API = f"{HOST}/wday/cxs/acme/AcmeCareers"
CO = Company("workday", "acme", "Acme", board="wd5/AcmeCareers")


def postings(n):
    return [{"title": f"Software Engineer {i}", "externalPath": f"/job/US-CA-San-Jose/Software-Engineer-{i}_R{i}",
             "locationsText": "San Jose, CA", "postedOn": "Posted 3 Days Ago" if i % 2 else "Posted Today",
             "bulletFields": [f"R{i}"]} for i in range(n)]


def routes(n=45, total=None):
    jobs = postings(n)

    def search(request):
        body = json.loads(request.content)
        assert request.method == "POST" and body["limit"] == 20
        page = jobs[body["offset"]:body["offset"] + 20]
        # Workday reports the total on the first page only
        return httpx.Response(200, json={"total": (total or n) if body["offset"] == 0 else 0, "jobPostings": page})

    r = {f"{API}/jobs": search}
    for i, j in enumerate(jobs):
        r[f"{API}{j['externalPath']}"] = {"jobPostingInfo": {
            "jobDescription": "<p>Build <b>distributed</b> systems. Salary: $150,000 - $190,000 per year.</p>",
            "startDate": "2027-01-05", "location": "San Jose, CA", "remoteType": "Hybrid" if i % 2 else "Remote"}}
    return r


def test_pages_until_total_and_builds_direct_urls():
    web = FakeWeb(routes(45))
    raw = workday.fetch(web.client(), CO, now=NOW)
    assert len(raw) == 45
    assert raw[0]["apply_url"] == f"https://{HOST}/AcmeCareers/job/US-CA-San-Jose/Software-Engineer-0_R0"
    assert all(is_direct(r["apply_url"], "acme") for r in raw)
    assert raw[0]["description"].startswith("Build distributed systems")
    assert raw[0]["posted_at"] == "2027-01-05" and raw[0]["work_model"] == "remote"
    assert raw[1]["structured"] == {"workplaceType": "hybrid"}


def test_detail_calls_are_capped_and_skip_known_jobs(monkeypatch):
    monkeypatch.setattr(workday, "DETAIL_CAP", 10)
    web = FakeWeb(routes(30))
    known = {p["externalPath"]: "x" for p in postings(5)}
    raw = workday.fetch(web.client(), CO, known=known, now=NOW)
    details = [c for c in web.calls if c.method == "GET" and "/job/" in c.url.path]
    assert len(details) == 10
    assert sum(1 for r in raw if r["description"]) == 10
    no_detail = [r for r in raw if not r["description"]]
    assert all(r["posted_at"] in ((NOW - timedelta(days=3)).strftime("%Y-%m-%dT00:00:00Z"),
                                  NOW.strftime("%Y-%m-%dT00:00:00Z")) for r in no_detail)


def test_relative_dates():
    now = datetime(2027, 1, 10, 15, tzinfo=UTC)
    assert workday.relative_posted("Posted Today", now) == "2027-01-10T00:00:00Z"
    assert workday.relative_posted("Posted Yesterday", now) == "2027-01-09T00:00:00Z"
    assert workday.relative_posted("Posted 7 Days Ago", now) == "2027-01-03T00:00:00Z"
    assert workday.relative_posted("Posted 30+ Days Ago", now) is None  # unknown, not guessed
    assert workday.relative_posted("", now) is None


def test_bad_board_config_and_missing_site():
    with pytest.raises(BoardNotFound):
        workday.fetch(FakeWeb({}).client(), Company("workday", "acme", "Acme", board="AcmeCareers"))
    with pytest.raises(BoardNotFound):
        workday.fetch(FakeWeb({}).client(), CO)  # endpoint 404


def test_robots_disallow_is_respected():
    web = FakeWeb(routes(5), robots={HOST: "User-agent: *\nDisallow: /wday/\n"})
    with pytest.raises(RobotsDisallowed):
        workday.fetch(web.client(), CO)
    assert not any(c.url.path.startswith("/wday/") for c in web.calls)


def test_other_tenants_pages_are_not_direct():
    assert not is_direct("https://evil.wd5.myworkdayjobs.com/AcmeCareers/job/x", "acme")
    assert not is_direct(f"https://{HOST}/wday/cxs/acme/AcmeCareers/jobs", "acme")
    assert not is_direct("https://acme.wd5.myworkdayjobs.com.evil.example/AcmeCareers/job/x", "acme")


def test_ingest_end_to_end_and_rerun_keeps_details(db, monkeypatch):
    monkeypatch.setattr(workday, "DETAIL_CAP", 20)
    report = ingest(db, FakeWeb(routes(25)).client(), [CO], now=lambda: NOW)
    assert report.boards_ok == 1 and report.quarantined == 0
    rows = db.query("SELECT COUNT(*), SUM(description <> ''), SUM(salary_min IS NOT NULL) FROM jobs")
    assert rows == [(25, 20, 20)]
    # second run: the 20 with details are known (no detail call); the other 5 get theirs now
    web = FakeWeb(routes(25))
    ingest(db, web.client(), [CO], now=lambda: NOW + timedelta(hours=6))
    assert len([c for c in web.calls if c.method == "GET" and "/job/" in c.url.path]) == 5
    assert db.query("SELECT COUNT(*), SUM(description <> ''), SUM(work_mode <> 'unknown') FROM jobs") == [(25, 25, 25)]
    assert db.query("SELECT COUNT(DISTINCT category) FROM jobs WHERE classification_status = 'classified'") == [(1,)]


def test_list_429_fails_board_and_closes_nothing(db, monkeypatch):
    monkeypatch.setattr(workday, "DETAIL_CAP", 25)
    ingest(db, FakeWeb(routes(10)).client(), [CO], now=lambda: NOW)
    refused = {f"{API}/jobs": (429, {"error": "slow down"})}
    report = ingest(db, FakeWeb(refused).client(), [CO], now=lambda: NOW + timedelta(hours=6))
    assert report.boards_failed == 1 and report.closed == 0
    assert db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'") == [(10,)]


def test_detail_429_stops_detail_calls_for_the_run():
    r = routes(8)
    first = postings(8)[0]["externalPath"]
    r[f"{API}{first}"] = (429, {})
    web = FakeWeb(r)
    raw = workday.fetch(web.client(), CO, now=NOW)
    assert len(raw) == 8 and not any(x["description"] for x in raw)  # all listed jobs kept, without details
    detail_paths = {c.url.path for c in web.calls if c.method == "GET" and "/job/" in c.url.path}
    assert detail_paths == {f"/wday/cxs/acme/AcmeCareers{first}"}


def test_budget_defers_slow_boards_and_rotates_them(db):
    from ingest.run import run_order

    other = Company("workday", "beta", "Beta", board="wd1/BetaJobs")
    gh = Company("greenhouse", "gamma", "Gamma")
    ticks = iter([0, 0, 0, 10_000, 10_000])  # start, gamma, acme, beta
    web = FakeWeb({**routes(3), "boards-api.greenhouse.io/v1/boards/gamma/jobs": {"jobs": []}})
    report = ingest(db, web.client(), [CO, other, gh], now=lambda: NOW, budget_seconds=60, clock=lambda: next(ticks))
    # greenhouse (fast) ran first, then acme; beta was deferred and nothing of beta's was touched
    assert report.deferred == ["workday/beta"] and report.boards_ok == 2
    assert not any("beta" in c.url.host for c in web.calls)
    # next run starts with the board that has gone longest without a successful fetch
    assert [c.slug for c in run_order(db, [CO, other, gh])] == ["gamma", "beta", "acme"]
