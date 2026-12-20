import httpx
import pytest

from ingest import ashby, greenhouse, lever, smartrecruiters
from ingest.base import BoardNotFound, Company
from tests.fakes import FakeWeb, ats_routes, lever_pages, load


def test_greenhouse_parse():
    rows = greenhouse.parse(load("greenhouse_acme.json"), Company("greenhouse", "acme", "Acme"))
    first = rows[0]
    assert first["external_id"] == "1001" and first["company"] == "Acme"
    assert first["posted_at"] == "2026-12-01T09:00:00-05:00"  # first_published preferred over updated_at
    assert first["description"] == "Build things & ship.\nPython"
    assert rows[1]["posted_at"] == "2026-12-11T10:00:00Z"


def test_lever_paginates_and_maps_fields():
    postings = [{"id": f"p{i}", "text": f"Role {i}", "hostedUrl": f"https://jobs.lever.co/acme/p{i}",
                 "createdAt": 1764597600000, "categories": {"location": "Remote"}} for i in range(150)]
    web = FakeWeb({"api.lever.co/v0/postings/acme": lever_pages(postings)})
    rows = lever.fetch(web.client(), Company("lever", "acme", "Acme"))
    assert len(rows) == 150 and rows[149]["apply_url"] == "https://jobs.lever.co/acme/p149"
    assert sum(1 for c in web.calls if c.url.path.startswith("/v0")) == 2


def test_lever_missing_site():
    with pytest.raises(BoardNotFound):
        lever.fetch(FakeWeb().client(), Company("lever", "nope", "Nope"))


def test_ashby_skips_unlisted_jobs():
    rows = ashby.parse(load("ashby_acme.json"), Company("ashby", "acme", "Acme"))
    assert [r["external_id"] for r in rows] == ["u-1"]
    assert rows[0]["location"] == "New York, NY • Remote" and rows[0]["work_model"] == "Hybrid"


def test_smartrecruiters_detail_calls_only_for_new_postings():
    web = FakeWeb(ats_routes())
    company = Company("smartrecruiters", "AcmeCo", "Acme")
    rows = smartrecruiters.fetch(web.client(), company)
    assert rows[0]["apply_url"] == "https://jobs.smartrecruiters.com/AcmeCo/7001-mechanical-engineer"
    assert rows[0]["description"] == "Design machines." and rows[0]["work_model"] == "hybrid"
    assert rows[1]["location"] == "Montreal, QC, CA"
    web2 = FakeWeb(ats_routes())
    smartrecruiters.fetch(web2.client(), company, known={"7001": "https://jobs.smartrecruiters.com/AcmeCo/7001-x",
                                                         "7002": "https://jobs.smartrecruiters.com/AcmeCo/7002-y"})
    assert not [c for c in web2.calls if c.url.path.endswith(("/7001", "/7002"))]


def test_client_is_anonymous_paced_and_backs_off():
    sleeps, hits = [], {"n": 0}

    def flaky(request):
        hits["n"] += 1
        return httpx.Response(429, headers={}) if hits["n"] <= 2 else httpx.Response(200, json={"jobs": []})

    web = FakeWeb({"boards-api.greenhouse.io/v1/boards/acme/jobs": flaky})
    client = web.client()
    client.sleep = sleeps.append
    greenhouse.fetch(client, Company("greenhouse", "acme", "Acme"))
    assert 1.0 in sleeps and 2.0 in sleeps  # exponential backoff on 429
    for call in web.calls:
        assert "authorization" not in call.headers and "cookie" not in call.headers


def test_backoff_and_pacing_are_jittered():
    sleeps, hits = [], {"n": 0}

    def flaky(request):
        hits["n"] += 1
        return httpx.Response(429) if hits["n"] <= 2 else httpx.Response(200, json={"jobs": []})

    web = FakeWeb({"boards-api.greenhouse.io/v1/boards/acme/jobs": flaky})
    client = web.client(rand=lambda: 1.0, jitter=0.2)
    client.sleep = sleeps.append
    greenhouse.fetch(client, Company("greenhouse", "acme", "Acme"))
    assert 1.2 in sleeps and 2.4 in sleeps  # exponential backoff plus up to 20% jitter
    assert any(0.5 < s <= 0.6 for s in sleeps)  # pacing: 0.5 s interval, jittered upward, never shorter
    assert client.min_interval == 0.5  # never faster than 2 requests/second per host


def test_client_has_explicit_timeouts():
    t = FakeWeb().client()._client.timeout
    assert (t.connect, t.read, t.write, t.pool) == (10.0, 30.0, 10.0, 10.0)


def test_robots_disallow_is_honoured():
    from ingest.http import RobotsDisallowed
    web = FakeWeb(ats_routes(), robots={"api.ashbyhq.com": "User-agent: *\nDisallow: /posting-api/"})
    with pytest.raises(RobotsDisallowed):
        ashby.fetch(web.client(), Company("ashby", "acme", "Acme"))
    assert not [c for c in web.calls if c.url.path.startswith("/posting-api")]


def test_smartrecruiters_planted_aggregator_url_is_rejected_by_the_gate():
    from ingest.normalize import RecordRejected, normalize
    rows = smartrecruiters.fetch(FakeWeb(ats_routes()).client(), Company("smartrecruiters", "AcmeCo", "Acme"))
    with pytest.raises(RecordRejected, match="aggregator"):
        normalize(rows[1], ats="smartrecruiters", company_slug="AcmeCo", fetched_at="2027-01-02T12:00:00Z")


def test_smartrecruiters_robots_txt_blocks_the_worker():
    from ingest.http import RobotsDisallowed
    web = FakeWeb(ats_routes(), robots={"api.smartrecruiters.com": "User-agent: LinkedInBot\nAllow: /v1/companies/\n"
                                                                   "User-agent: *\nDisallow: /"})
    with pytest.raises(RobotsDisallowed):
        smartrecruiters.fetch(web.client(), Company("smartrecruiters", "AcmeCo", "Acme"))
