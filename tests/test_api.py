"""API tests on a seeded SQLite database with a fixed clock. Jobs here are written for the tests."""

import io
import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from api import params as P
from api.app import make_app
from api.query import search
from db import store
from ingest.dedupe import dedupe
from ingest.normalize import normalize
from ingest.url_validator import is_direct

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


def iso(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


# (ext, title, location, days ago, structured, description)
SEED = [
    ("1", "Machine Learning Engineer", "Remote - US", 2, {"workplaceType": "remote"}, "PyTorch. Salary: $180K–$220K."),
    ("2", "Senior Applied AI Engineer", "Remote (EMEA)", 5, {"workplaceType": "remote"}, ""),
    ("3", "AI Research Scientist, Alignment", "San Francisco, CA", 3, {"workplaceType": "onsite"}, ""),
    ("4", "Machine Learning Engineer, Ranking", "Remote - US", 20, {"workplaceType": "remote"}, ""),  # too old
    ("5", "Backend Engineer", "Remote - US", 1, {"workplaceType": "remote"}, "Python and Go. Salary: $150K–$170K."),
    ("6", "Data Scientist", "New York, NY", 4, {"workplaceType": "hybrid"}, "Machine learning for ads."),
    ("7", "Account Executive", "Remote - US", 1, {"workplaceType": "remote"}, "Sell AI products."),
    ("8", "Inference Engineer", "London, UK", 6, {"workplaceType": "hybrid"}, "Salary: £120,000 - £150,000 per year."),
    ("9", "Chief of Staff", "Remote - US", 2, {"workplaceType": "remote"}, ""),  # uncategorized
]


def job(ext, title, location, days, structured, description, slug="acme", ats="lever"):
    return normalize({"external_id": ext, "title": title, "company": slug.title(), "location": location,
                      "description": description, "apply_url": f"https://jobs.lever.co/{slug}/{ext}",
                      "posted_at": iso(days), "structured": structured},
                     ats=ats, company_slug=slug, fetched_at=iso(0))


@pytest.fixture
def seeded(db):
    jobs = [job(*row) for row in SEED]
    jobs.append(job("10", "Machine Learning Engineer", "Remote - US", 1, {"workplaceType": "remote"}, "",
                    slug="globex"))
    store.upsert_groups(db, dedupe(jobs), iso(0))
    return db


def run(db, qs):
    return search(db, P.parse(qs), now=NOW)


def titles(body):
    return sorted(r["title"] for r in body["results"])


def test_api_ai_remote_7d(seeded):
    body = run(seeded, "category=ai&work_mode=remote&posted_within=7")
    assert titles(body) == ["Machine Learning Engineer", "Machine Learning Engineer", "Senior Applied AI Engineer"]
    assert body["meta"]["total"] == 3
    for r in body["results"]:
        assert r["category"] == "ai" and r["work_mode"] == "remote" and r["apply_url"].startswith("https://")
    wm = {f["value"]: f["count"] for f in body["facets"]["work_mode"]}
    assert wm == {"remote": 3, "onsite": 1, "hybrid": 1}  # disjunctive: own filter ignored
    cat = {f["value"]: f["count"] for f in body["facets"]["category"]}
    assert cat == {"ai": 3, "software-engineering": 1}


def test_multi_select_is_or_within_and_across_groups(seeded):
    body = run(seeded, "work_mode=remote,hybrid&category=data&category=ai&posted_within=7")
    assert titles(body) == ["Data Scientist", "Inference Engineer", "Machine Learning Engineer",
                            "Machine Learning Engineer", "Senior Applied AI Engineer"]


def test_selected_options_are_kept_with_zero_count(seeded):
    body = run(seeded, "work_mode=remote&country=JP")
    jp = [f for f in body["facets"]["country"] if f["value"] == "JP"]
    assert jp == [{"value": "JP", "count": 0, "selected": True}]
    assert body["meta"]["total"] == 0


def test_status_defaults_to_cs_roles(seeded):
    assert "Account Executive" not in titles(run(seeded, ""))
    assert "Chief of Staff" in titles(run(seeded, "status=uncategorized"))
    assert run(seeded, "status=all")["meta"]["total"] == 10


def test_full_text_search_ranks_title_matches_first(seeded):
    body = run(seeded, "q=machine learning")
    order = [r["title"] for r in body["results"]]
    assert order[-1] == "Data Scientist"  # description-only match comes last
    assert body["meta"]["sort"] == "relevance"


@pytest.mark.parametrize("q", ['" OR 1=1 --', "title:secret*", "NEAR(a b)", "'; DROP TABLE jobs; --", "%_\\"])
def test_search_input_is_inert(seeded, q):
    from urllib.parse import quote
    run(seeded, f"q={quote(q)}")  # no error, no injection
    assert seeded.query("SELECT COUNT(*) FROM jobs")[0][0] == 10


def test_salary_filter_and_sort_stay_within_currency(seeded):
    body = run(seeded, "status=all&salary_currency=USD&salary_period=year&salary_min=160000&sort=salary_desc")
    assert [r["title"] for r in body["results"]] == ["Machine Learning Engineer", "Backend Engineer"]
    assert all(r["salary"]["currency"] == "USD" for r in body["results"])
    gbp = run(seeded, "salary_currency=GBP&salary_period=year")
    assert titles(gbp) == ["Inference Engineer"]


def test_country_filter_uses_every_location(seeded):
    seeded.execute("INSERT INTO job_locations (job_id, position, raw, country) "
                   "SELECT id, 9, 'Tokyo, Japan', 'JP' FROM jobs WHERE title = 'Inference Engineer'")
    seeded.commit()
    assert titles(run(seeded, "country=JP")) == ["Inference Engineer"]


def test_pagination_is_stable(seeded):
    a = run(seeded, "status=all&page_size=3&page=1")["results"]
    b = run(seeded, "status=all&page_size=3&page=2")["results"]
    c = run(seeded, "status=all&page_size=3&page=4")["results"]
    ids = [r["id"] for r in a + b + c]
    assert len(ids) == len(set(ids))
    assert run(seeded, "status=all&page_size=3")["meta"]["pages"] == 4


def test_rows_failing_the_url_gate_are_withheld(seeded):
    seeded.execute("UPDATE jobs SET apply_url = 'https://www.indeed.com/viewjob?jk=1' WHERE title = 'Backend Engineer'")
    seeded.commit()
    body = run(seeded, "category=software-engineering")
    assert body["results"] == [] and body["meta"]["withheld"] == 1


def test_inactive_jobs_are_not_served(seeded):
    seeded.execute("UPDATE jobs SET status = 'expired' WHERE title = 'Backend Engineer'")
    seeded.commit()
    assert run(seeded, "category=software-engineering")["meta"]["total"] == 0


@pytest.mark.parametrize("qs, message", [
    ("foo=1", "unknown parameter"),
    ("page_size=101", "page_size"),
    ("page=0", "page"),
    ("sort=salary_desc", "salary sorts need"),
    ("salary_min=100000", "salary_min needs"),
    ("sort=relevance", "needs q"),
    ("country=USA", "2-letter"),
    ("category=astrology", "not one of the allowed"),
    ("work_mode=moon", "not one of the allowed"),
    ("posted_within=999", "posted_within"),
    ("q=" + "x" * 201, "at most 200"),
    ("status=x", "status must be"),
    ("page=1&page=2", "only once"),
])
def test_invalid_parameters(qs, message):
    with pytest.raises(P.ParamError) as e:
        P.parse(qs)
    assert any(message in m for m in e.value.errors)


def call(app, path, method="GET", qs=""):
    out = {}

    def start(status, headers):
        out["status"], out["headers"] = status, dict(headers)

    body = b"".join(app({"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": qs,
                         "wsgi.input": io.BytesIO()}, start))
    return out["status"], out["headers"], json.loads(body)


def test_wsgi_routes_and_headers(seeded):
    app = make_app(open_db=lambda: _Borrowed(seeded))
    status, headers, body = call(app, "/api/jobs", qs="category=ai")
    assert status.startswith("200") and body["meta"]["total"] >= 1
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert call(app, "/jobboard/api/jobs", qs="category=ai")[0].startswith("200")
    assert call(app, "/api/jobs", qs="foo=1")[0].startswith("400")
    assert call(app, "/api/jobs", method="POST")[0].startswith("405")
    assert call(app, "/api/nope")[0].startswith("404")
    assert call(app, "/etc/passwd")[0].startswith("404")
    assert call(app, "/api/health")[2] == {"ok": True, "jobs": 10}
    assert len(call(app, "/api/taxonomy")[2]["categories"]) == 10


def test_internal_errors_do_not_leak(seeded):
    def boom():
        raise RuntimeError("secret connection string")
    status, _, body = call(make_app(open_db=boom), "/api/jobs")
    assert status.startswith("500") and body == {"error": "internal error"}


class _Borrowed:
    """Lend the fixture's connection to the app without letting it close it."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    def close(self):
        pass


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="set TEST_POSTGRES_URL")
def test_api_on_postgres(monkeypatch):
    monkeypatch.undo()
    db = store.DB(os.environ["TEST_POSTGRES_URL"])
    for t in ("job_locations", "classification_overrides", "job_postings", "quarantine", "ingest_log", "jobs",
              "collection_state", "http_cache", "schema_migrations"):
        db.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    db.commit()
    store.migrate(db)
    jobs = [job(*row) for row in SEED]
    jobs.append(job("10", "Machine Learning Engineer", "Remote - US", 1, {"workplaceType": "remote"}, "",
                    slug="globex"))
    store.upsert_groups(db, dedupe(jobs), iso(0))
    body = run(db, "category=ai&work_mode=remote&posted_within=7")
    assert body["meta"]["total"] == 3
    assert run(db, "q=machine learning")["results"][-1]["title"] == "Data Scientist"
    db.close()


def test_api_never_migrates_and_reports_503_until_migrated(tmp_path):
    from db.migrate import main as migrate_main

    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    app = make_app(database_url=url)
    status, _, body = call(app, "/api/jobs")
    assert status.startswith("503") and body == {"error": "database not migrated"}
    probe = store.DB(url)
    assert probe.query("SELECT name FROM sqlite_master WHERE type = 'table'") == []  # nothing was created
    probe.close()
    assert migrate_main(["--database-url", url, "--check"]) == 1
    assert migrate_main(["--database-url", url]) == 0
    assert migrate_main(["--database-url", url, "--check"]) == 0
    assert call(make_app(database_url=url), "/api/jobs")[0].startswith("200")


BRIEF_URLS = [  # the example requests from the original brief, verbatim
    "category=ai&remote=true&posted_within=7d",
    "category=cybersecurity&posted_within=24h",
    "category=data&subcategory=data-scientist&seniority=new-grad",
    "category=software-engineering&country=US&visa_sponsorship=yes",
    "q=python&work_mode=hybrid&city=New%20York",
    "salary_min=120000&currency=USD&salary_period=annual",
]


def test_brief_aliases_map_to_canonical_params():
    p = P.parse(BRIEF_URLS[0])
    assert p.filters == {"category": ["ai"], "work_mode": ["remote"]} and p.posted_within_hours == 168
    assert P.parse(BRIEF_URLS[1]).posted_within_hours == 24
    assert P.parse(BRIEF_URLS[2]).filters["seniority"] == ["entry"]
    assert P.parse(BRIEF_URLS[3]).filters["visa"] == ["yes"]
    assert P.parse(BRIEF_URLS[4]).filters["city"] == ["New York"]
    p = P.parse(BRIEF_URLS[5])
    assert (p.salary_min, p.salary_currency, p.salary_period) == (120000, "USD", "year")
    assert P.parse("remote=false").filters["work_mode"] == ["hybrid", "onsite"]
    with pytest.raises(P.ParamError):
        P.parse("remote=true&work_mode=hybrid")


@pytest.mark.parametrize("qs", BRIEF_URLS)
def test_brief_example_requests_return_only_matching_jobs(seeded, qs):
    p = P.parse(qs)
    body = search(seeded, p, now=NOW)
    cols = "id, category, subcategory, seniority, work_mode, visa_sponsorship, salary_currency, salary_period, " \
           "COALESCE(salary_max, salary_min), COALESCE(posted_at, first_seen_at), status, classification_status"
    for r in body["results"]:
        (_, cat, sub, level, mode, visa, cur, per, pay, posted, status, cstatus), = seeded.query(
            f"SELECT {cols} FROM jobs WHERE id = ?", (r["id"],))
        f = p.filters
        assert status == "active" and cstatus == "classified" and is_direct(r["apply_url"], r["company_slug"])
        assert cat in f.get("category", [cat]) and sub in f.get("subcategory", [sub])
        assert level in f.get("seniority", [level]) and mode in f.get("work_mode", [mode])
        assert visa in f.get("visa", [visa])
        if p.posted_within_hours:
            assert posted >= (NOW - timedelta(hours=p.posted_within_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if p.salary_min is not None:
            assert (cur, per) == (p.salary_currency, p.salary_period) and pay >= p.salary_min
        for key, col in (("country", "country"), ("city", "city")):
            if key in f:
                vals = {v for (v,) in seeded.query(f"SELECT lower({col}) FROM job_locations WHERE job_id = ?",
                                                     (r["id"],))}
                assert vals & {v.lower() for v in f[key]}


def test_city_filter(seeded):
    assert titles(run(seeded, "city=new%20york")) == ["Data Scientist"]
    assert titles(run(seeded, "city=London")) == ["Inference Engineer"]


def test_salary_range_overlap_semantics(seeded):
    # seeded USD/year ranges: ML Engineer 180k-220k, Backend 150k-170k
    base = "status=all&salary_currency=USD&salary_period=year"
    assert titles(run(seeded, base + "&salary_max=160000")) == ["Backend Engineer"]
    assert titles(run(seeded, base + "&salary_min=165000&salary_max=185000")) == [
        "Backend Engineer", "Machine Learning Engineer"]  # both ranges overlap [165k, 185k]
    assert titles(run(seeded, base + "&salary_min=171000&salary_max=179000")) == []
    with pytest.raises(P.ParamError, match="must not exceed"):
        P.parse(base + "&salary_min=2&salary_max=1")
    with pytest.raises(P.ParamError, match="salary_max needs"):
        P.parse("salary_max=1")


def test_ingestion_time_is_never_used_as_posting_date(seeded):
    seeded.execute("UPDATE jobs SET posted_at = NULL WHERE title = 'Backend Engineer'")  # first_seen is today
    seeded.commit()
    assert "Backend Engineer" not in titles(run(seeded, "posted_within=7d"))
    newest = run(seeded, "category=software-engineering&category=ai")["results"]
    assert newest[-1]["title"] == "Backend Engineer"  # undated jobs sort after dated ones
    assert run(seeded, "category=software-engineering&category=ai&sort=oldest")["results"][-1]["title"] == \
        "Backend Engineer"


def test_city_facet_is_case_insensitive_and_disjunctive(seeded):
    body = run(seeded, "status=all&city=new%20york")
    city = {f["value"]: f for f in body["facets"]["city"]}
    assert city["New York"]["selected"] is True and city["New York"]["count"] == 1
    assert "San Francisco" in city  # other cities still counted (own filter ignored)


def test_workday_is_an_allowed_ats_filter():
    from api.params import parse

    assert parse("ats=workday").filters["ats"] == ["workday"]


def test_hide_stalled_leaves_out_long_open_and_recycled_roles(seeded):
    seeded.execute("UPDATE jobs SET posted_at = ?, first_seen_at = ? WHERE title = 'Inference Engineer'",
                   (iso(90), iso(90)))
    seeded.execute("UPDATE jobs SET repost_count_90d = 3 WHERE title = 'Data Scientist'")
    seeded.commit()
    everything = titles(run(seeded, "status=all"))
    shown = titles(run(seeded, "status=all&hide_stalled=true"))
    assert "Inference Engineer" in everything and "Data Scientist" in everything
    assert "Inference Engineer" not in shown and "Data Scientist" not in shown
    assert set(shown) == set(everything) - {"Inference Engineer", "Data Scientist"}
    rows = {r["title"]: r for r in run(seeded, "status=all")["results"]}
    assert rows["Data Scientist"]["repost_count_90d"] == 3
    with pytest.raises(P.ParamError):
        P.parse("hide_stalled=maybe")


def test_rows_carry_the_path_of_the_roles_own_page(seeded):
    from ingest.public import canonical_id
    from ingest.seo import job_path
    for r in run(seeded, "")["results"]:
        ((ext, cstatus),) = seeded.query("SELECT external_id, classification_status FROM jobs WHERE id = ?", [r["id"]])
        if cstatus == "classified":
            expected = job_path({"canonical_id": canonical_id(r["ats"], r["company_slug"], ext),
                                 "company_slug": r["company_slug"], "title": r["title"]})
            assert r["page"] == expected and expected.startswith(f"/jobs/{r['company_slug']}/")
        else:
            assert r["page"] == ""
