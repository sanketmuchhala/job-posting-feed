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


def test_a_large_new_board_costs_a_bounded_number_of_queries_per_job(db):
    """Regression: matching a new job against its company's existing jobs ran one query per candidate, so a
    never-fetched board with n jobs cost ~n²/2 queries and pushed hourly runs past the runner's time limit."""
    from ingest.dedupe import dedupe
    from ingest.normalize import normalize
    n = 400
    jobs = [normalize({"external_id": str(i), "title": f"Software Engineer {i}", "company": "Bigco",
                       "location": "Remote", "description": "Python.",
                       "apply_url": f"https://jobs.lever.co/bigco/{i}"},
                      ats="lever", company_slug="bigco", fetched_at="2027-01-01T00:00:00Z") for i in range(n)]
    calls = []
    real = db._run

    def counting(sql, params):
        calls.append(sql)
        return real(sql, params)
    db._run = counting
    counts = store.upsert_groups(db, dedupe(jobs), "2027-01-01T00:00:00Z")
    db._run = real
    assert counts["new"] == n
    matching = [s for s in calls if "FROM jobs j WHERE j.company_norm" in s or "SELECT ats FROM job_postings" in s]
    assert len(matching) <= n  # one candidate query per new job, none per candidate
    assert len(calls) < 60 * n


def test_cross_ats_match_still_found_when_the_company_has_many_same_ats_jobs(db):
    """The same role on a second ATS still merges into the existing job, past many same-ATS postings."""
    from ingest.dedupe import dedupe
    from ingest.normalize import normalize

    def job(ats, ext, title, url):
        return normalize({"external_id": ext, "title": title, "company": "Bigco", "location": "New York, NY",
                          "description": "", "apply_url": url}, ats=ats, company_slug="bigco",
                         fetched_at="2027-01-01T00:00:00Z")
    lever = [job("lever", str(i), f"Data Engineer {i}", f"https://jobs.lever.co/bigco/{i}") for i in range(50)]
    lever.append(job("lever", "x", "Staff Platform Engineer", "https://jobs.lever.co/bigco/x"))
    store.upsert_groups(db, dedupe(lever), "2027-01-01T00:00:00Z")
    gh = job("greenhouse", "9", "Staff Platform Engineer", "https://boards.greenhouse.io/bigco/jobs/9")
    counts = store.upsert_groups(db, dedupe([gh]), "2027-01-02T00:00:00Z")
    assert counts["new"] == 0
    (jid,) = db.query("SELECT job_id FROM job_postings WHERE ats = 'lever' AND external_id = 'x'")[0]
    assert {a for (a,) in db.query("SELECT ats FROM job_postings WHERE job_id = ?", (jid,))} == {"lever", "greenhouse"}


def _one(desc="Python and Postgres.", title="Backend Engineer"):
    from ingest.dedupe import dedupe
    from ingest.normalize import normalize
    return dedupe([normalize({"external_id": "1", "title": title, "company": "Acme", "location": "New York, NY",
                              "description": desc, "apply_url": "https://jobs.lever.co/acme/1"},
                             ats="lever", company_slug="acme", fetched_at="2027-01-01T00:00:00Z")])


def _stamps(db):
    return db.query("SELECT classified_at, enriched_at, stack_tags FROM jobs")[0]


def test_unchanged_jobs_are_not_reclassified_or_reenriched_each_run(db):
    store.upsert_groups(db, _one(), "2027-01-01T00:00:00Z")
    first = _stamps(db)
    counts = store.upsert_groups(db, _one(), "2027-01-01T01:00:00Z")
    assert counts["updated"] == 1 and counts["unchanged"] == 1
    assert _stamps(db) == first
    assert db.query("SELECT last_seen_at FROM jobs")[0][0] == "2027-01-01T01:00:00Z"  # still marked as seen


def test_changed_description_is_reenriched(db):
    store.upsert_groups(db, _one(), "2027-01-01T00:00:00Z")
    counts = store.upsert_groups(db, _one(desc="Rust and Kubernetes."), "2027-01-01T01:00:00Z")
    assert counts["unchanged"] == 0
    enriched_at, tags = db.query("SELECT enriched_at, stack_tags FROM jobs")[0]
    assert enriched_at == "2027-01-01T01:00:00Z" and "rust" in tags and "postgresql" not in tags


def test_stale_versions_and_pending_classification_are_redone(db):
    store.upsert_groups(db, _one(), "2027-01-01T00:00:00Z")
    db.execute("UPDATE jobs SET enrich_version = '0.9'")
    db.commit()
    assert store.upsert_groups(db, _one(), "2027-01-01T01:00:00Z")["unchanged"] == 0
    db.execute("UPDATE jobs SET classification_status = 'pending'")
    db.commit()
    assert store.upsert_groups(db, _one(), "2027-01-01T02:00:00Z")["unchanged"] == 0
    assert db.query("SELECT classification_status FROM jobs")[0][0] != "pending"


def test_time_spent_storing_counts_against_the_run_budget(db, monkeypatch):
    """Storing happens per board, so a slow insert defers the remaining boards instead of overrunning."""
    from ingest import run as run_mod
    t = [0.0]
    real = store.upsert_groups

    def slow(*args, **kwargs):
        t[0] += 100.0  # each board takes 100 s to store
        return real(*args, **kwargs)
    monkeypatch.setattr(run_mod.store, "upsert_groups", slow)
    companies = [Company("greenhouse", "acme", "Acme"), Company("lever", "acme", "Acme"),
                 Company("ashby", "acme", "Acme")]
    report = ingest(db, FakeWeb(ats_routes()).client(), companies, now=lambda: NOW, budget_seconds=150,
                    clock=lambda: t[0])
    assert report.boards_ok == 2 and len(report.deferred) == 1
    assert report.new > 0 and db.query("SELECT COUNT(*) FROM jobs")[0][0] == report.new
