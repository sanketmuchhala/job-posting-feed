"""ingest/compact.py: format 2 of v1/index-compact.json is lossless for every field it carries."""
import json
import os
from pathlib import Path

from ingest import compact, lineage
from ingest.lineage import parse_ts

SNAP = "2027-01-10T12:00:00Z"


def rec(cid, url, *, slug=None, days=3, reposts=0, seen="2027-01-07T08:30:00Z", **kw):
    ats, board, ext = cid.split(":", 2)
    base = {"canonical_id": cid, "company_slug": slug or board, "company": (slug or board).title(),
            "title": "Software Engineer", "category": "backend", "work_model": "remote", "seniority": "senior",
            "visa_sponsorship": None, "compensation": {"min_usd": 150000, "max_usd": 190000},
            "stack_tags": ["python", "go"], "ai_coding_tools": [], "location": "Remote, US", "apply_url": url,
            "liveness": {"days_open": days, "repost_count_90d": reposts, "first_seen_at": seen,
                         "staleness_tier": lineage.staleness(days, reposts)}}
    base.update(kw)
    return base


CASES = [
    rec("greenhouse:acme:7000123", "https://boards.greenhouse.io/acme/jobs/7000123?gh_jid=7000123"),
    rec("greenhouse:acme:7000456", "https://boards.greenhouse.io/acme/jobs/7000456?gh_jid=7000456", days=0,
        seen="2027-01-10T09:00:00Z", visa_sponsorship=True, work_model=None, seniority=None),
    rec("greenhouse:acme:0042", "https://acme.com/careers/0042", title="Leading zero id"),  # not a plain int
    rec("greenhouse:acme:7000999", "https://elsewhere.example/apply?id=1", compensation=None),  # no template
    rec("ashby:beta:3f1c2a9e-5b6d-4c7e-8f90-a1b2c3d4e5f6",
        "https://jobs.ashbyhq.com/beta/3f1c2a9e-5b6d-4c7e-8f90-a1b2c3d4e5f6", days=95, reposts=3,
        seen="2026-10-01T00:00:00Z", visa_sponsorship=False, ai_coding_tools=["claude-code", "mcp"]),
    rec("ashby:beta:3F1C2A9E-5B6D-4C7E-8F90-A1B2C3D4E5F7", "https://jobs.ashbyhq.com/beta/3F1C2A9E-5B6D-4C7E-8F90-A1B2C3D4E5F7"),
    rec("lever:beta-eu:abc", "https://jobs.eu.lever.co/beta/abc", slug="beta"),  # id prefix differs from beta's
    rec("workday:capone:/job/Cambridge-MA/Engineer_R100-1",
        "https://capone.wd1.myworkdayjobs.com/en-US/Careers/job/Cambridge-MA/Engineer_R100-1", seen=None),
    rec("workday:capone:/job/NYC/Engineer_R101-1", "https://capone.wd1.myworkdayjobs.com/en-US/Careers/job/NYC/Engineer_R101-1",
        stack_tags=["a", "b", "c", "d", "e", "f", "g", "h"], title="T" * 200, location="L" * 90),
]


def test_round_trip_is_exact_for_every_field():
    doc = compact.encode(CASES, SNAP)
    doc = json.loads(json.dumps(doc))  # what a client parses
    expected = {r["canonical_id"]: compact.row(r, parse_ts(SNAP)) for r in CASES}
    got = compact.decode(doc)
    assert len(got) == len(CASES) == doc["n"]
    for j in got:
        assert j == expected[j["id"]]


def test_caps_and_derived_fields():
    got = {j["id"]: j for j in compact.decode(compact.encode(CASES, SNAP))}
    wd = got["workday:capone:/job/NYC/Engineer_R101-1"]
    assert len(wd["title"]) == 120 and len(wd["location"]) == 60 and wd["stack_tags"] == list("abcdef")
    assert got["ashby:beta:3f1c2a9e-5b6d-4c7e-8f90-a1b2c3d4e5f6"]["staleness_tier"] == "evergreen_or_stalled"
    fresh = got["greenhouse:acme:7000456"]
    assert fresh["hours_since_first_seen"] == 3 and fresh["first_seen"] == "2027-01-10"
    old = got["ashby:beta:3f1c2a9e-5b6d-4c7e-8f90-a1b2c3d4e5f6"]
    assert old["hours_since_first_seen"] is None and old["first_seen"] == "2026-10-01"  # older than HOURS_DAYS
    assert got["workday:capone:/job/Cambridge-MA/Engineer_R100-1"]["first_seen"] == ""


def test_ids_and_urls_are_not_stored_whole_when_a_template_fits():
    doc = compact.encode(CASES, SNAP)
    text = json.dumps(doc["cols"]["x"])
    assert "3f1c2a9e-5b6d" not in text and "7000123" in text  # UUID packed to base64; first numeric id is a delta of 0
    assert sum(isinstance(u, int) for u in doc["cols"]["u"]) >= 6


def test_rejects_unknown_format():
    import pytest
    with pytest.raises(ValueError):
        compact.decode({"v": 1})


FIXTURE = Path(__file__).resolve().parent.parent / "worker" / "test" / "compact-v2.json"


def fixture_text() -> str:
    doc = compact.encode(CASES, SNAP)
    return json.dumps({"doc": doc, "expected": compact.decode(doc)}, ensure_ascii=False, indent=1) + "\n"


def test_worker_and_browser_parity_fixture_is_current():
    """worker/test and web/tests decode this document and must get Python's rows exactly.
    Regenerate with: JOBSBOARD_WRITE_FIXTURES=1 uv run pytest tests/test_compact.py"""
    if os.environ.get("JOBSBOARD_WRITE_FIXTURES"):
        FIXTURE.write_text(fixture_text())
    assert FIXTURE.read_text() == fixture_text()
