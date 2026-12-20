import httpx

from ingest.run import ingest
from refresh.expiry import refresh, verdict
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes
from tests.test_ingest import COMPANIES


def test_verdicts():
    assert verdict(404) == verdict(410) == "expired"
    assert verdict(200, "https://jobs.lever.co/acme/aa-11") == "alive"
    assert verdict(200, "https://job-boards.greenhouse.io/acme?error=true") == "expired"
    for status in (403, 429, 500, 503, None):
        assert verdict(status) == "unknown"


def test_refresh_expires_404_and_410_and_keeps_the_rest(db):
    ingest(db, FakeWeb(ats_routes()).client(), COMPANIES, now=lambda: NOW)
    urls = dict(db.query("SELECT apply_url, id FROM jobs"))
    gone = "https://jobs.lever.co/acme/aa-11"
    removed = "https://jobs.ashbyhq.com/acme/u-1"
    flaky = "https://boards.greenhouse.io/acme/jobs/1002"
    assert gone not in urls  # the Lever twin merged into the employer-domain Greenhouse job
    gone = "https://acme.example/careers/1001?gh_jid=1001"

    def page(request):
        url = str(request.url)
        if url == gone:
            return httpx.Response(404)
        if url == removed:
            return httpx.Response(410)
        if url == flaky:
            return httpx.Response(503)
        return httpx.Response(200, text="<html>ok</html>")

    web = FakeWeb()
    web.routes = {f"{httpx.URL(u).host}{httpx.URL(u).path}": page for u in urls}
    report = refresh(db, web.client(), now=lambda: NOW)
    assert report.checked == len(urls) and report.expired == 2 and report.unknown == 1
    status = dict(db.query("SELECT apply_url, status FROM jobs"))
    assert status[gone] == status[removed] == "expired" and status[flaky] == "active"
    assert db.query("SELECT last_check_status FROM jobs WHERE apply_url = ?", (flaky,)) == [(503,)]


def test_export_drops_expired_jobs(db, tmp_path):
    import json

    from ingest.export import export
    ingest(db, FakeWeb(ats_routes()).client(), COMPANIES, now=lambda: NOW)
    total = export(db, tmp_path, now=NOW)
    db.execute("UPDATE jobs SET status = 'expired' WHERE ats = 'ashby'")
    assert export(db, tmp_path, now=NOW) == total - 1
    data = json.loads((tmp_path / "data" / "jobs.json").read_text())
    assert all(r[data["columns"].index("ats")] != "ashby" for r in data["jobs"])
    assert (tmp_path / "index.html").is_file() and (tmp_path / "data" / "jobs.csv").read_text().startswith("title,")


def test_export_keeps_legacy_columns_and_appends_cs_columns(db, tmp_path):
    """Existing consumers read the first 11 columns by position; they must never move."""
    from ingest import export as E

    assert E.COLUMNS[:11] == ["id", "title", "company", "location", "work_model", "posted", "url", "tracks",
                              "first_seen", "role", "ats"]
    assert E.COLUMNS[11:] == E.CS_COLUMNS
    assert E.CSV_COLUMNS[:10] == ["title", "company", "location", "role", "job_type", "work_model", "posted_date",
                                  "apply_url", "ats", "first_seen_at"]
