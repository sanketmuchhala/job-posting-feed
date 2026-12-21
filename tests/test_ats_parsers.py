"""Phase 1.2 fetchers: conditional GET, Lever's HTML glitch, Recruitee, Pinpoint, HN Who is hiring."""

from datetime import timedelta

import httpx
import pytest

from ingest import hn, lever, pinpoint, recruitee
from ingest.base import Company, UpstreamGlitch
from ingest.http import USER_AGENT
from ingest.normalize import normalize
from ingest.run import ingest
from ingest.url_validator import UrlRejected, classify_url, is_direct
from tests.conftest import NOW
from tests.fakes import FakeWeb

ASHBY = "api.ashbyhq.com/posting-api/job-board/acme"
ASHBY_BODY = {"jobs": [{"id": "a1", "title": "Backend Engineer", "isListed": True,
                        "jobUrl": "https://jobs.ashbyhq.com/acme/a1", "location": "Remote",
                        "publishedAt": "2026-12-01T00:00:00Z", "descriptionPlain": "Build APIs."}]}


def test_user_agent_is_the_honest_project_identity():
    assert USER_AGENT == "JobsBoardDev/1.0 (+https://jobsboard.dev/about; open-ats-index)"


def etag_route(body, etag='W/"v1"'):
    def handler(request):
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304)
        return httpx.Response(200, json=body, headers={"ETag": etag})
    return handler


def test_unchanged_board_answers_304_and_keeps_its_jobs_open(db):
    web = FakeWeb({ASHBY: etag_route(ASHBY_BODY)})
    acme = [Company("ashby", "acme", "Acme")]
    first = ingest(db, web.client(), acme, now=lambda: NOW)
    assert (first.new, first.not_modified) == (1, 0)
    assert db.query("SELECT etag FROM http_cache") == [('W/"v1"',)]  # validators travel with the database
    # A new client (a new run, another machine) loads the validators from the database.
    second = ingest(db, web.client(), acme, now=lambda: NOW + timedelta(hours=1))
    assert (second.not_modified, second.closed, second.boards_ok) == (1, 0, 1)
    assert web.calls[-1].headers["If-None-Match"] == 'W/"v1"'
    assert db.query("SELECT status FROM jobs") == [("active",)]
    (seen,) = db.query("SELECT last_seen_at FROM job_postings")[0]
    assert seen == "2027-01-02T13:00:00Z"
    log = db.query("SELECT outcome FROM ingest_log WHERE company_slug = 'acme' ORDER BY run_at")
    assert [o for (o,) in log] == ["ok", "not_modified"]


def test_board_without_validators_is_fetched_plainly(db):
    web = FakeWeb({ASHBY: ASHBY_BODY})  # no ETag header
    ingest(db, web.client(), [Company("ashby", "acme", "Acme")], now=lambda: NOW)
    ingest(db, web.client(), [Company("ashby", "acme", "Acme")], now=lambda: NOW + timedelta(hours=1))
    assert "If-None-Match" not in web.calls[-1].headers
    assert db.query("SELECT COUNT(*) FROM http_cache") == [(0,)]


LEVER = "api.lever.co/v0/postings/acme"
POSTING = {"id": "l1", "text": "Platform Engineer", "hostedUrl": "https://jobs.lever.co/acme/l1",
           "categories": {"location": "NYC"}, "createdAt": 1764547200000}


def test_lever_html_glitch_is_retried_then_parsed():
    replies = iter([httpx.Response(200, text="<html>oops</html>", headers={"content-type": "text/html"}),
                    httpx.Response(200, json=[POSTING])])
    web = FakeWeb({LEVER: lambda req: next(replies)})
    jobs = lever.fetch(web.client(), Company("lever", "acme", "Acme"))
    assert [j["external_id"] for j in jobs] == ["l1"]


def test_lever_html_glitch_fails_closed(db):
    html = httpx.Response(200, text="<html>oops</html>", headers={"content-type": "text/html; charset=utf-8"})
    web = FakeWeb({LEVER: lambda req: html})
    with pytest.raises(UpstreamGlitch):
        lever.fetch(web.client(), Company("lever", "acme", "Acme"))
    # Inside a run: the board fails, so none of its jobs can be closed.
    ok = FakeWeb({LEVER: [POSTING]})
    ingest(db, ok.client(), [Company("lever", "acme", "Acme")], now=lambda: NOW)
    report = ingest(db, web.client(), [Company("lever", "acme", "Acme")], now=lambda: NOW + timedelta(hours=1))
    assert (report.boards_failed, report.closed) == (1, 0)
    assert db.query("SELECT status FROM jobs") == [("active",)]


LEVER_EU = "api.eu.lever.co/v0/postings/acme-eu"
POSTING_EU = dict(POSTING, id="e1", hostedUrl="https://jobs.eu.lever.co/acme-eu/e1")


def test_lever_eu_site_is_read_from_the_eu_api_and_keeps_its_eu_apply_url(db):
    from ingest import roster
    web = FakeWeb({LEVER_EU: [POSTING_EU]})
    company = Company("lever", "acme-eu", "Acme EU", board="eu")
    jobs = lever.fetch(web.client(), company)
    assert [str(c.url.host) for c in web.calls if c.url.path != "/robots.txt"] == ["api.eu.lever.co"]
    assert jobs[0]["apply_url"] == "https://jobs.eu.lever.co/acme-eu/e1"
    assert classify_url("https://jobs.eu.lever.co/acme-eu/e1") == "ats"
    with pytest.raises(UrlRejected):
        classify_url("https://api.eu.lever.co/v0/postings/acme-eu/e1")  # the API is not a posting page
    assert not is_direct("https://api.eu.lever.co/v0/postings/acme-eu/e1")
    # The roster spells an EU site "eu/{slug}"; the job ids stay lever:{slug}:{id}.
    row = roster.Row(company_slug="acme-eu", company_name="Acme EU", ats_provider="lever", board_token="eu/acme-eu",
                     tier="B", sector="other", careers_url=roster.careers_url("lever", "eu/acme-eu"))
    assert roster.validate([row]) == []
    assert row.careers_url == "https://jobs.eu.lever.co/acme-eu"
    c = roster.to_company(row)
    assert (c.slug, c.board) == ("acme-eu", "eu") and roster.to_row(c).board_token == "eu/acme-eu"
    assert roster.to_company(roster.Row("acme", "Acme", "lever", "acme", "B", "other")).board == ""
    report = ingest(db, web.client(), [company], now=lambda: NOW)
    assert report.new == 1
    assert db.query("SELECT apply_url FROM jobs") == [("https://jobs.eu.lever.co/acme-eu/e1",)]


@pytest.mark.parametrize("host", ["api.lever.co", "api.eu.lever.co"])
def test_lever_requests_are_at_least_one_second_apart(host):
    """Lever's robots.txt asks Crawl-delay: 1; the floor holds even when robots.txt cannot be read."""
    import itertools

    from ingest.http import PoliteClient
    t, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        t[0] += s
    at: list[float] = []
    web = FakeWeb({f"{host}/v0/postings/acme": [POSTING]})  # no robots.txt: 404, so no Crawl-delay

    def transport(request):
        at.append(t[0])
        return web(request)
    client = PoliteClient(transport=httpx.MockTransport(transport), sleep=sleep, clock=lambda: t[0],
                          rand=lambda: 0.0, min_interval=0.5)
    for _ in range(4):
        client.get(f"https://{host}/v0/postings/acme", params={"mode": "json"})
    assert len(at) == 5  # robots.txt, then 4 API requests: every request to the host is paced
    assert all(b - a >= 1.0 for a, b in itertools.pairwise(at)), at
    # other hosts keep the 2 req/s default
    at.clear()
    t[0] = 100.0
    web = FakeWeb({"api.ashbyhq.com/x": {"jobs": []}})
    c2 = PoliteClient(transport=httpx.MockTransport(transport), sleep=sleep, clock=lambda: t[0], rand=lambda: 0.0)
    for _ in range(3):
        c2.get("https://api.ashbyhq.com/x")
    assert [round(b - a, 3) for a, b in itertools.pairwise(at)] == [0.5, 0.5, 0.5]


def test_lever_multi_page_board_never_uses_conditional_get():
    many = [dict(POSTING, id=f"l{i}", hostedUrl=f"https://jobs.lever.co/acme/l{i}") for i in range(150)]

    def pages(request):
        skip = int(request.url.params["skip"])
        return httpx.Response(200, json=many[skip:skip + 100], headers={"ETag": f'"p{skip}"'})
    web = FakeWeb({LEVER: pages})
    client = web.client()
    assert len(lever.fetch(client, Company("lever", "acme", "Acme"))) == 150
    assert client.validators == {}


RECRUITEE = {"offers": [
    {"id": 11, "title": "Senior Data Engineer", "status": "published",
     "careers_url": "https://acme.recruitee.com/o/senior-data-engineer",
     "location": "Amsterdam, Netherlands", "country_code": "NL", "remote": False, "hybrid": True, "on_site": False,
     "description": "<p>Build &amp; run pipelines.</p>", "requirements": "<ul><li>Python</li></ul>",
     "salary": {"min": "70000", "max": "90000", "currency": "EUR", "period": "year"},
     "published_at": "2026-12-18 18:38:39 UTC", "mailbox_email": "jobs@example.com"},
    {"id": 12, "title": "Draft role", "status": "draft", "careers_url": "https://acme.recruitee.com/o/draft"},
]}


def test_recruitee_parses_published_offers_and_drops_private_fields():
    web = FakeWeb({"acme.recruitee.com/api/offers/": RECRUITEE})
    jobs = recruitee.fetch(web.client(), Company("recruitee", "acme", "Acme"))
    assert [j["external_id"] for j in jobs] == ["11"]
    j = jobs[0]
    assert j["work_model"] == "hybrid" and "Build & run pipelines." in j["description"] and "Python" in j["description"]
    assert j["structured"]["salary_range"]["currency"] == "EUR"
    assert "jobs@example.com" not in repr(j)
    job = normalize(j, ats="recruitee", company_slug="acme", fetched_at="2026-12-20T00:00:00Z")
    assert job.apply_url_kind == "ats" and job.posted_at == "2026-12-18T18:38:39Z"


def test_recruitee_non_json_fails_closed():
    web = FakeWeb({"acme.recruitee.com/api/offers/": (200, "<html>maintenance</html>")})
    with pytest.raises(UpstreamGlitch):
        recruitee.fetch(web.client(), Company("recruitee", "acme", "Acme"))


PINPOINT = {"data": [
    {"id": "397950", "title": "Site Reliability Engineer", "url": "https://acme.pinpointhq.com/en/postings/ac31",
     "location": {"name": "Cincinnati, OH"}, "workplace_type": "onsite", "description": "<p>Keep it up.</p>",
     "compensation_visible": True, "compensation_minimum": 120000, "compensation_maximum": 150000,
     "compensation_currency": "USD", "compensation_frequency": "year"},
    {"id": "397951", "title": "QA Engineer", "url": "https://acme.pinpointhq.com/en/postings/ac32",
     "location": {"name": "Remote"}, "workplace_type": "remote", "compensation_visible": False,
     "compensation_minimum": 1, "compensation_maximum": 2, "compensation_currency": "USD"},
]}


def test_pinpoint_parses_and_hides_invisible_compensation():
    web = FakeWeb({"acme.pinpointhq.com/postings.json": PINPOINT})
    jobs = pinpoint.fetch(web.client(), Company("pinpoint", "acme", "Acme"))
    assert [j["title"] for j in jobs] == ["Site Reliability Engineer", "QA Engineer"]
    assert jobs[0]["structured"]["salary_range"]["min"] == 120000
    assert jobs[1]["structured"]["salary_range"] is None
    assert jobs[0]["posted_at"] is None  # the feed has no date: age comes from first_seen_at


@pytest.mark.parametrize("url,slug,kind", [
    ("https://acme.recruitee.com/o/backend-engineer", "acme", "ats"),
    ("https://acme.pinpointhq.com/en/postings/1", "acme", "ats"),
    ("https://careers.acme.com/o/backend-engineer", "acme", "employer"),
])
def test_url_gate_accepts_subdomain_ats_pages(url, slug, kind):
    assert classify_url(url, slug) == kind


@pytest.mark.parametrize("url,slug", [
    ("https://other.recruitee.com/o/x", "acme"),             # another company's board
    ("https://api.recruitee.com/c/1/offers", "acme"),       # API host, not a page
    ("https://acme.recruitee.com/", "acme"),                # no posting
    ("https://acme.pinpointhq.com.evil.com/postings/1", "acme"),  # lookalike
    ("https://a.b.pinpointhq.com/postings/1", "a"),         # nested subdomain
])
def test_url_gate_rejects_bad_subdomain_ats_pages(url, slug):
    with pytest.raises(UrlRejected):
        classify_url(url, slug)


THREAD = {"hits": [{"objectID": "900", "title": "Ask HN: Who wants to be hired? (December 2026)"},
                   {"objectID": "901", "title": "Ask HN: Who is hiring? (December 2026)"}]}
ITEM = {"id": 901, "children": [
    {"id": 1, "type": "comment", "created_at": "2026-12-01T16:05:00Z",
     "text": 'WireScreen (Series A) | Senior Software Engineer (Backend) | NYC - hybrid | Full-time | $180k-$225k'
             '<p>We build things. Apply: <a href="https://jobs.ashbyhq.com/wirescreen/123" rel="nofollow">'
             'https://jobs.ashbyhq.com/wirescreen/123</a>'},
    {"id": 2, "type": "comment", "created_at": "2026-12-01T16:06:00Z",
     "text": 'Shepherd | ONSITE | San Francisco, CA<p>Great company, see <a href="https://shepherd.com/careers">'
             'careers</a>'},                                   # no role field: skipped
    {"id": 3, "type": "comment", "created_at": "2026-12-01T16:07:00Z",
     "text": 'Acme | Backend Engineer | REMOTE (US)<p><a href="https://www.linkedin.com/jobs/view/1">apply</a>'},
    {"id": 4, "type": "comment", "created_at": "2026-12-01T16:08:00Z",
     "text": 'Qualcomm | Canada | Full Time | Engineer | Remote(Canada)| QEMU<p>'
             '<a href="https://news.ycombinator.com/item?id=5">hn</a> '
             '<a href="https://careers.qualcomm.com/careers/job/446">job</a>'},
]}


def test_hn_parses_only_posts_with_a_role_and_a_direct_link():
    web = FakeWeb({"hn.algolia.com/api/v1/search_by_date": THREAD, "hn.algolia.com/api/v1/items/901": ITEM})
    jobs = hn.fetch(web.client(), Company("hn_whoishiring", "whoishiring", "HN Who is hiring"))
    assert [(j["external_id"], j["company"], j["title"]) for j in jobs] == [
        ("1", "WireScreen", "Senior Software Engineer (Backend)"), ("4", "Qualcomm", "Engineer")]
    assert jobs[0]["work_model"] == "hybrid" and jobs[1]["work_model"] == "remote"
    assert jobs[0]["apply_url"] == "https://jobs.ashbyhq.com/wirescreen/123"
    assert jobs[1]["apply_url"] == "https://careers.qualcomm.com/careers/job/446"  # never the HN link
    # The gate checks HN links without the board slug, so an employer's ATS page passes.
    job = normalize(jobs[0], ats="hn_whoishiring", company_slug="whoishiring", fetched_at="2026-12-20T00:00:00Z")
    assert job.apply_url_kind == "ats" and job.company == "WireScreen"


def test_hn_liveness_buckets_and_verdicts():
    urls = [f"https://example{i}.com/jobs/{i}" for i in range(500)]
    assert {hn.bucket(u) for u in urls} == set(range(24))
    web = FakeWeb({
        "gone.example.com/jobs/1": (404, "no"),
        "home.example.com/jobs/1": lambda r: httpx.Response(301, headers={"location": "https://home.example.com/"}),
        "home.example.com/": (200, "<html>home</html>"),
        "closed.example.com/jobs/1": lambda r: (httpx.Response(405) if r.method == "HEAD" else
                                                httpx.Response(200, text="Sorry, this position has been filled.")),
        "live.example.com/jobs/1": (200, "<html>Apply now</html>"),
        "busy.example.com/jobs/1": (503, "later"),
    })
    c = web.client()
    assert hn.check_liveness(c, "https://gone.example.com/jobs/1") == "expired"
    assert hn.check_liveness(c, "https://home.example.com/jobs/1") == "expired"
    assert hn.check_liveness(c, "https://closed.example.com/jobs/1") == "expired"
    assert hn.check_liveness(c, "https://live.example.com/jobs/1") == "alive"
    assert hn.check_liveness(c, "https://busy.example.com/jobs/1") == "unknown"
    range_get = [r for r in web.calls if r.url.host == "closed.example.com" and r.method == "GET"
                 and r.url.path != "/robots.txt"]
    assert range_get and range_get[0].headers["Range"] == "bytes=0-4095"


def test_is_direct_still_rejects_aggregators_for_hn():
    assert not is_direct("https://www.linkedin.com/jobs/view/1")
