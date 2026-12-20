import json

import httpx
import yaml

from ingest import verify_companies as vc
from ingest.base import Company
from tests.fakes import FakeWeb, ats_routes

NOW = "2027-01-02T12:00:00Z"


def gh_job(i, title, url):
    return {"id": i, "title": title, "absolute_url": url, "location": {"name": "Remote"}, "content": "",
            "first_published": "2026-12-01T00:00:00Z"}


def web(extra=None):
    routes = ats_routes()
    routes["boards-api.greenhouse.io/v1/boards/acme"] = {"name": "Acme"}
    routes.update(extra or {})
    return FakeWeb(routes)


def test_greenhouse_board_verified_with_identity():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
        gh_job(1, "Software Engineer", "https://acme.example/jobs/1"),
        gh_job(2, "Account Executive", "https://acme.example/jobs/2")]}})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme Inc."), "candidate", NOW)
    assert (r.status, r.jobs, r.parsed, r.direct, r.cs_jobs, r.identity) == ("verified", 2, 2, 2, 1, "confirmed")
    assert r.sample["title"] == "Software Engineer"


def test_not_found_is_invalid():
    r = vc.verify(web().client(), Company("greenhouse", "nope", "Nope"), "candidate", NOW)
    assert (r.status, r.http) == ("invalid", "not_found")


def test_server_error_is_transient_not_invalid():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": (503, {"error": "down"})})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "current", NOW)
    assert (r.status, r.http) == ("transient", "503")


def test_rate_limit_is_transient():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": lambda req: httpx.Response(
        429, headers={"Retry-After": "0"})})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "current", NOW)
    assert r.status == "transient"


def test_identity_mismatch_is_invalid():
    w = web({"boards-api.greenhouse.io/v1/boards/acme": {"name": "Globex"},
             "boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
                 gh_job(1, "Software Engineer", "https://acme.example/jobs/1")]}})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "candidate", NOW)
    assert r.status == "invalid" and r.identity == "mismatch"


def test_no_direct_urls_is_invalid():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
        gh_job(1, "Software Engineer", "https://boards.greenhouse.io/embed/job_app?for=acme&token=1"),
        gh_job(2, "Data Scientist", "https://www.indeed.com/viewjob?jk=2")]}})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "candidate", NOW)
    assert r.status == "invalid" and r.parsed == 0
    assert "adapter parsed no jobs" in r.reasons


def test_empty_board_is_invalid():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": []}})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "candidate", NOW)
    assert r.status == "invalid" and "no listed jobs" in r.reasons


def test_no_cs_jobs_needs_review():
    w = web({"boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
        gh_job(1, "Account Executive", "https://acme.example/jobs/1")]}})
    r = vc.verify(w.client(), Company("greenhouse", "acme", "Acme"), "candidate", NOW)
    assert r.status == "needs_review"


def test_disabled_source_is_invalid_without_requests():
    w = web()
    r = vc.verify(w.client(), Company("smartrecruiters", "AcmeCo", "Acme"), "candidate", NOW)
    assert r.status == "invalid" and w.calls == []


def test_lever_and_ashby_identity_is_slug_based():
    assert vc.slug_plausible("matchgroup", "Match Group")
    assert vc.slug_plausible("andurilindustries", "Anduril Industries")
    assert vc.slug_plausible("oscar", "Oscar Health")
    assert not vc.slug_plausible("globex", "Acme")
    r = vc.verify(web().client(), Company("lever", "acme", "Acme"), "candidate", NOW)
    assert r.identity == "slug_plausible"


def test_reports_and_additions(tmp_path):
    results = [
        vc.Result("greenhouse", "acme", "Acme", "Widgets", "candidate", status="verified"),
        vc.Result("ashby", "newco", "New Co", "AI", "candidate", status="verified"),
        vc.Result("greenhouse", "bad", "Bad", "", "candidate", status="invalid", reasons=["no listed jobs"]),
        vc.Result("greenhouse", "stripe", "Stripe", "", "current", status="invalid", reasons=["x"]),
    ]
    jp, mp = vc.write_reports(results, tmp_path, NOW)
    assert json.loads(jp.read_text())["counts"] == {"verified": 2, "invalid": 2}
    assert "| greenhouse | acme | Acme | candidate | verified |" in mp.read_text()
    cfg = tmp_path / "companies.yml"
    cfg.write_text("# keep me\ngreenhouse:\n  - {slug: stripe, name: Stripe, industry: Fintech}\n\nlever:\n"
                   "  - {slug: zoox, name: Zoox, industry: AV}\n")
    added = vc.add_verified(results, cfg)
    assert [r.slug for r in added] == ["acme", "newco"]
    text = cfg.read_text()
    assert text.startswith("# keep me\n")
    data = yaml.safe_load(text)
    assert [e["slug"] for e in data["greenhouse"]] == ["stripe", "acme"]  # existing kept, never removed
    assert [e["slug"] for e in data["ashby"]] == ["newco"]
    assert vc.add_verified(results, cfg) == []  # idempotent


def test_committed_companies_were_all_verified():
    """Every roster board was verified live: in the verification report, or by scripts/bootstrap_companies.py
    (which adds only boards verify() marks verified and records that in the row's notes)."""
    from ingest import roster
    from ingest.config import DEFAULT_PATH, load_companies
    report = json.loads((vc.REPORTS / "company_verification.json").read_text())
    ok = {(r["ats"], r["slug"]) for r in report["results"] if r["status"] == "verified"}
    assert {(c.ats, c.slug) for c in load_companies(DEFAULT_PATH)} <= ok
    for row in roster.read(roster.DEFAULT_CSV):
        c = roster.to_company(row)
        assert (c.ats, c.slug) in ok or row.notes.startswith(("bootstrap ", "from config/companies.yml")), row
