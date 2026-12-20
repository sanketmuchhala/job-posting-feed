"""Phase 1.3: lineage, SimHash merge, repost counting, fail-closed two-poll closure, staleness."""

from datetime import timedelta

import pytest

from ingest import lineage
from ingest.base import Company
from ingest.run import ingest
from tests.conftest import NOW
from tests.fakes import FakeWeb

ASHBY = "api.ashbyhq.com/posting-api/job-board/acme"
JD = ("We are building the sync engine that powers collaborative editing for millions of users. You will design "
      "conflict free replicated data types, own the websocket gateway, profile Postgres queries, and mentor "
      "engineers on distributed systems. Experience with TypeScript and Rust is a plus.")


def job(jid, title="Backend Engineer", desc=JD, loc="New York, NY"):
    return {"id": jid, "title": title, "isListed": True, "jobUrl": f"https://jobs.ashbyhq.com/acme/{jid}",
            "location": loc, "descriptionPlain": desc}


def board(*jobs):
    return {ASHBY: {"jobs": list(jobs)}}


def run(db, routes, hours):
    now = NOW + timedelta(hours=hours)
    r = ingest(db, FakeWeb(routes).client(), [Company("ashby", "acme", "Acme")], now=lambda: now)
    from db.enrichment import apply
    for (jid,) in db.query("SELECT id FROM jobs WHERE enrich_version IS NULL"):
        apply(db, jid, lineage.stamp(now))
    lineage.run(db, now)
    return r


def status(db):
    return dict(db.query("SELECT external_id, status FROM jobs"))


@pytest.mark.parametrize("title,expected", [
    ("Senior Backend Engineer (Remote)", "senior backend engineer"),
    ("Backend Engineer - REQ-12345", "backend engineer"),
    ("Data Engineer (2026) JR_4521", "data engineer"),
    ("ML Engineer (Multiple Openings)", "ml engineer"),
    ("Software Engineer - Multiple Positions", "software engineer"),
])
def test_title_norm_strips_requisition_ids_and_noise(title, expected):
    assert lineage.title_norm(title) == expected


def test_lineage_id_is_stable_across_requisition_numbers():
    a = lineage.lineage_key("acme", "Backend Engineer R-1001", "new-york-ny-us")
    b = lineage.lineage_key("acme", "Backend Engineer (Remote) R-2002", "new-york-ny-us")
    assert a == b and len(a) == 16
    assert a != lineage.lineage_key("acme", "Backend Engineer", "remote-us")


def test_location_norm_buckets():
    assert lineage.location_norm("New York", "NY", "US", "onsite", None) == "new-york-ny-us"
    assert lineage.location_norm(None, None, "US", "remote", "us") == "remote-us"
    assert lineage.location_norm(None, None, None, "remote", None) == "remote-global"
    assert lineage.location_norm(None, None, "DE", "remote", None) == "remote-de"


LONG_JD = " ".join(f"Responsibility {i}: you will {verb} the {thing} with the team." for i, (verb, thing) in enumerate(
    [(v, t) for v in ("design", "build", "operate", "review", "test", "document") for t in (
        "sync engine", "websocket gateway", "storage layer", "query planner", "billing service", "search index",
        "deploy pipeline", "metrics stack")]))


def test_simhash_is_close_for_lightly_edited_text_and_far_for_different_text():
    a = lineage.simhash(LONG_JD)
    b = lineage.simhash(LONG_JD.replace("the billing service", "the payments service", 1))
    c = lineage.simhash(" ".join(f"Sales goal {i}: close {i * 3} contracts in region {i % 7}." for i in range(40)))
    assert lineage.hamming(a, b) <= lineage.SIMHASH_MAX < lineage.hamming(a, c)
    assert lineage.simhash("too short") is None


def test_one_clean_miss_never_closes_two_do(db):
    run(db, board(job("a1"), job("a2", "Frontend Engineer", "Different text entirely " * 10)), 0)
    run(db, board(job("a1")), 1)
    assert status(db) == {"a1": "active", "a2": "active"}  # absent once: still open
    run(db, board(job("a1")), 2)
    assert status(db) == {"a1": "active", "a2": "closed"}


def test_a_miss_then_a_sighting_resets_the_count(db):
    run(db, board(job("a1"), job("a2", "Frontend Engineer")), 0)
    run(db, board(job("a1")), 1)
    run(db, board(job("a1"), job("a2", "Frontend Engineer")), 2)
    run(db, board(job("a1")), 3)
    assert status(db)["a2"] == "active"
    assert db.query("SELECT missed_polls FROM jobs WHERE external_id = 'a2'") == [(1,)]


def test_failed_or_empty_fetch_never_counts_as_a_miss(db):
    run(db, board(job("a1"), job("a2", "Frontend Engineer")), 0)
    for h in (1, 2, 3):
        run(db, {ASHBY: (500, {"error": "down"})}, h)
    assert status(db) == {"a1": "active", "a2": "active"}
    assert db.query("SELECT MAX(missed_polls) FROM jobs") == [(0,)]


def test_tweaked_title_with_same_description_joins_the_lineage(db):
    run(db, board(job("a1", "Backend Engineer")), 0)
    run(db, board(job("a1", "Backend Engineer"), job("a9", "Backend Engineer, Sync")), 1)
    (l1,), (l9,) = db.query("SELECT lineage_id FROM jobs ORDER BY external_id")
    assert l1 == l9


def test_repost_after_48h_absence_counts_once(db):
    run(db, board(job("a1")), 0)
    run(db, board(), 1)  # the only job vanished: board empty -> held, not a miss
    run(db, {ASHBY: {"jobs": [job("z", "Designer", "x " * 30)]}}, 2)
    run(db, {ASHBY: {"jobs": [job("z", "Designer", "x " * 30)]}}, 3)
    assert status(db)["a1"] == "closed"
    run(db, {ASHBY: {"jobs": [job("z", "Designer", "x " * 30), job("a2")]}}, 3 + 72)  # reposted 3 days later
    counts = dict(db.query("SELECT external_id, repost_count_90d FROM jobs"))
    assert counts["a2"] == 1 and counts["a1"] == 1 and counts["z"] == 0


def test_successor_within_72h_counts_and_quick_flip_flop_does_not_double_count(db):
    run(db, board(job("a1"), job("z", "Designer", "x " * 30)), 0)
    run(db, board(job("a2"), job("z", "Designer", "x " * 30)), 1)  # new id appears while a1 misses once
    run(db, board(job("a2"), job("z", "Designer", "x " * 30)), 2)  # a1 closes ~2h after a2 appeared
    counts = dict(db.query("SELECT external_id, repost_count_90d FROM jobs"))
    assert counts["a1"] == counts["a2"] == 1


def test_reopened_posting_counts_only_after_48h(db):
    run(db, board(job("a1"), job("z", "Designer", "x " * 30)), 0)
    run(db, board(job("z", "Designer", "x " * 30)), 1)
    run(db, board(job("z", "Designer", "x " * 30)), 2)
    run(db, board(job("a1"), job("z", "Designer", "x " * 30)), 3)  # back after 1 hour: a glitch, not a repost
    assert dict(db.query("SELECT external_id, repost_count_90d FROM jobs"))["a1"] == 0
    run(db, board(job("z", "Designer", "x " * 30)), 4)
    run(db, board(job("z", "Designer", "x " * 30)), 5)
    run(db, board(job("a1"), job("z", "Designer", "x " * 30)), 5 + 50)  # back after 50 hours
    assert dict(db.query("SELECT external_id, repost_count_90d FROM jobs"))["a1"] == 1


def test_reposts_older_than_90_days_drop_out(db):
    seen = NOW - timedelta(days=200)
    events = lineage.lineage_events([(seen, seen + timedelta(days=1)), (seen + timedelta(days=5), None)], [])
    assert len(events) == 1 and events[0] < NOW - timedelta(days=90)


@pytest.mark.parametrize("days,reposts,tier", [
    (0, 0, "fresh"), (7, 0, "fresh"), (3, 1, "active"), (8, 0, "active"), (30, 1, "active"),
    (31, 0, "extended"), (10, 2, "extended"), (60, 2, "extended"), (61, 0, "evergreen_or_stalled"),
    (5, 3, "evergreen_or_stalled"),
])
def test_staleness_tiers(days, reposts, tier):
    assert lineage.staleness(days, reposts) == tier


def test_days_open_prefers_the_ats_publish_date():
    assert lineage.days_open("2026-12-01T00:00:00Z", "2026-12-20T00:00:00Z", NOW) == 32
    assert lineage.days_open(None, "2026-12-31T00:00:00Z", NOW) == 2


def test_pipeline_start_is_recorded_once(db):
    run(db, board(job("a1")), 0)
    first = lineage.pipeline_start(db)
    run(db, board(job("a1"), job("a2", "Frontend Engineer")), 5)
    assert lineage.pipeline_start(db) == first == "2027-01-02T12:00:00Z"


def test_no_defamatory_labels_anywhere_in_the_published_vocabulary():
    import ingest.lineage as L
    import ingest.public as P
    text = " ".join([L.OBSERVATIONAL_NOTE, L.STALE_NOTE, *L.TIERS]).lower()
    for word in ("fake", "scam", "fraud", "ghost job", "bad faith", "lie"):
        assert word not in text
    assert "not employer hiring intent" in L.OBSERVATIONAL_NOTE
    assert P.OBSERVATIONAL_NOTE == L.OBSERVATIONAL_NOTE
