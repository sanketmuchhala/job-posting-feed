"""Phase 2.1: static /v1 artifacts, Markdown, CLI tables, Atom feeds, badges."""

import gzip
import json
import xml.etree.ElementTree as ET
from datetime import timedelta

import pytest

from ingest import artifacts, compact, lineage
from ingest.export import export
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes
from tests.test_ingest import run


@pytest.fixture
def site(db, tmp_path):
    run(db, FakeWeb(ats_routes()))
    lineage.run(db, NOW)
    export(db, tmp_path, now=NOW + timedelta(hours=1))
    return tmp_path


def test_every_artifact_is_written(site):
    for rel in ("v1/jobs.json", "v1/jobs.jsonl", "v1/index-compact.json", "v1/fresh-24h.json", "v1/companies.json",
                "v1/stats.json", "v1/meta.json", "v1/schema.json", "v1/ai.md", "v1/fresh-24h.md", "v1/remote.md",
                "v1/h1b.md", "v1/cli/ai.txt", "v1/cli/h1b.txt", "v1/cli/fresh.txt", "feeds/all.xml",
                "feeds/ai-ml.xml", "feeds/h1b-sponsors.xml", "badges/live-roles.svg", "badges/repost-rate.svg",
                "badges/agent-ready.svg", "data/jobs.json"):
        assert (site / rel).is_file(), rel


def test_jobs_json_envelope_and_records(site):
    doc = json.loads((site / "v1/jobs.json").read_text())
    meta, jobs = doc["meta"], doc["jobs"]
    assert meta["total_matching"] == len(jobs) > 0 and meta["etag"].startswith("sha256:")
    assert "not employer hiring intent" in meta["observational_note"]
    for j in jobs:
        assert j["apply_url"].startswith("https://") and j["direct_ats_verified"] is True
        assert j["liveness"]["staleness_tier"] in lineage.TIERS
    lines = (site / "v1/jobs.jsonl").read_text().splitlines()
    assert [json.loads(x)["canonical_id"] for x in lines] == [j["canonical_id"] for j in jobs]


def test_each_job_has_a_shard_with_markdown_and_history(site):
    from ingest.public import shard_path
    for j in json.loads((site / "v1/jobs.json").read_text())["jobs"]:
        shard = json.loads((site / shard_path(j["canonical_id"])).read_text())
        assert shard["canonical_id"] == j["canonical_id"] and isinstance(shard["description_markdown"], str)
        assert len(shard["description_markdown"]) <= 4000 and shard["lineage_history"]


def test_compact_index_holds_every_open_role_under_budget(site):
    raw = (site / "v1/index-compact.json").read_bytes()
    doc = json.loads(raw)
    recs = json.loads((site / "v1/jobs.json").read_text())["jobs"]
    assert doc["v"] == artifacts.INDEX_FORMAT and doc["meta"]["total_active"] == len(recs)
    assert doc["meta"]["trimmed"] == 0 and doc["meta"]["included"] == len(recs)
    assert len(gzip.compress(raw, 9)) < artifacts.COMPACT_BUDGET
    meta = json.loads((site / "v1/meta.json").read_text())["compact_index"]
    assert meta["included"] == len(recs) and meta["trimmed"] == 0 and meta["format"] == artifacts.INDEX_FORMAT
    v2, _ = artifacts.build_compact(recs, doc["generated_at"], fmt=2)  # the format the Worker reads next
    assert {j["id"] for j in compact.decode(v2)} == {r["canonical_id"] for r in recs} and v2["meta"]["trimmed"] == 0


def test_category_indexes_cover_every_role_of_their_category(site):
    recs = json.loads((site / "v1/jobs.json").read_text())["jobs"]
    files = sorted((site / "v1/index").glob("*.json"))
    assert {f.stem for f in files} == {r["category"] for r in recs}
    for f in files:
        got = {j["id"] for j in compact.decode(json.loads(f.read_text()))}
        assert got == {r["canonical_id"] for r in recs if r["category"] == f.stem}


def test_compact_index_trims_only_when_over_budget_and_says_so(monkeypatch):
    def rec(i, days):
        return {"canonical_id": f"ashby:co{i}:{i}", "company_slug": f"co{i}", "company": f"Company {i}",
                "title": f"Engineer {i} " + "x" * 80, "category": "backend", "work_model": None, "seniority": None,
                "visa_sponsorship": None, "compensation": None, "stack_tags": [], "ai_coding_tools": [],
                "location": "Somewhere", "apply_url": f"https://jobs.ashbyhq.com/co{i}/{i}" + "a" * 40,
                "liveness": {"days_open": days, "repost_count_90d": 0, "first_seen_at": "2027-01-01T00:00:00Z",
                             "staleness_tier": lineage.staleness(days, 0)}}
    recs = [rec(i, 90 - i % 90) for i in range(400)]
    doc, _ = artifacts.build_compact(recs, "2027-01-02T12:00:00Z", fmt=2)
    assert doc["meta"]["trimmed"] == 0 and doc["n"] == 400
    monkeypatch.setattr(artifacts, "COMPACT_TARGET", 4000)
    doc, size = artifacts.build_compact(recs, "2027-01-02T12:00:00Z", fmt=2)
    kept = compact.decode(doc)
    assert size <= 4000 and 0 < len(kept) < 400
    assert doc["meta"]["trimmed"] == 400 - len(kept) and doc["meta"]["total_active"] == 400
    assert max(j["days_open"] for j in kept) <= min(r["liveness"]["days_open"] for r in recs
                                                    if r["canonical_id"] not in {j["id"] for j in kept})


def test_markdown_front_matter_and_table(site):
    md = (site / "v1/remote.md").read_text()
    head, body = md.split("---\n", 2)[1:]
    assert "total_matching:" in head and "mcp_endpoint: https://jobsboard.dev/mcp" in head
    assert "observational_note:" in head
    assert "| Company | Role | Location / Mode | Comp (USD) | Open | Reposts (90d) | Direct ATS Apply |" in body


def test_cli_table_has_ansi_and_fits_terminal(site):
    txt = (site / "v1/cli/ai.txt").read_text()
    assert "\x1b[1;37m" in txt and "claude mcp add --transport http jobsboard https://jobsboard.dev/mcp" in txt


def test_atom_feeds_are_valid_and_link_to_the_employer(site):
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.parse(site / "feeds/all.xml").getroot()
    assert root.find("a:id", ns).text == "https://jobsboard.dev/feeds/all.xml"
    entries = root.findall("a:entry", ns)
    assert entries
    for e in entries:
        assert e.find("a:link", ns).get("href").startswith("https://")
        assert e.find("a:id", ns).text.startswith("urn:jobsboard:")
        assert "Days open:" in e.find("a:summary", ns).text


def test_badges_are_small_svg(site):
    for f in (site / "badges").rglob("*.svg"):
        svg = f.read_text()
        assert svg.startswith("<svg") and len(svg.encode()) < 2048
        ET.fromstring(svg)


def test_badge_escapes_text():
    svg = artifacts.badge("A&B <co>", "1")
    ET.fromstring(svg)
    assert "A&amp;B &lt;co&gt;" in svg


def test_schema_is_draft_2020_12_and_records_conform(site):
    schema = json.loads((site / "v1/schema.json").read_text())
    assert schema["$schema"].endswith("2020-12/schema")
    props = schema["properties"]
    for j in json.loads((site / "v1/jobs.json").read_text())["jobs"]:
        assert set(schema["required"]) <= set(j)
        assert j["category"] in props["category"]["enum"]
        assert j["seniority"] in props["seniority"]["enum"]


def test_no_accusatory_labels_in_any_artifact(site):
    for f in site.rglob("*"):
        if f.is_file() and f.suffix in (".json", ".md", ".txt", ".xml", ".svg"):
            text = f.read_text().lower()
            for word in ("fake job", "ghost job", "scam"):
                assert word not in text, f
