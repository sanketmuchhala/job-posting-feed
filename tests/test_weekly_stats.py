"""Weekly receipts: metric math on a synthetic 90-day ledger, valid SVG for all five charts, the OG card and page.
The jobs here are synthetic and written for the tests."""
import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("weekly_stats", ROOT / "scripts" / "weekly_stats.py")
ws = importlib.util.module_from_spec(spec)
sys.modules["weekly_stats"] = ws
spec.loader.exec_module(ws)

NOW = datetime(2027, 1, 3, 2, 0, tzinfo=UTC)
START = NOW - timedelta(days=90)
CHARTS = ["longevity-breakdown", "median-lifespan", "coding-agent-race", "pay-visa-transparency",
          "net-hiring-velocity"]


def d(days_ago: float) -> datetime:
    return NOW - timedelta(days=days_ago)


def J(company="acme", category="backend", seniority="senior", ats="greenhouse", country="US", seen=10.0,
      posted=None, closed=None, **kw):
    return ws.Job(company=company, category=category, seniority=seniority, ats=ats, country=country,
                  first_seen=d(seen), posted=d(posted) if posted is not None else None,
                  closed=d(closed) if closed is not None else None, **kw)


def test_lifespan_excludes_burn_in_seed_postings_unless_the_ats_dated_them():
    jobs = [
        # first seen on day 1 of observation, no ATS date: true start unknown -> excluded
        *[J(seen=90, closed=80) for _ in range(20)],
        # first seen on day 2 but the ATS dated it: kept, 20 days from publish to close
        *[J(seen=89, posted=120, closed=100) for _ in range(15)],
        # after burn-in: 10, 20, 30, 40, 50 days to close, three of each
        *[J(seen=70, closed=70 - n) for n in (10, 20, 30, 40, 50) for _ in range(3)],
    ]
    out = ws.lifespans(jobs, START, NOW)
    (senior,) = out["seniority"]
    assert senior["n"] == 30
    assert senior["median"] == 20.0  # 10 x3, 20 x18, 30 x3, 40 x3, 50 x3
    assert senior["p25"] == 20.0 and senior["p75"] == 30.0


def test_lifespan_hides_groups_below_the_minimum_n():
    jobs = [J(seen=50, closed=40, seniority="intern") for _ in range(ws.MIN_N - 1)]
    (row,) = ws.lifespans(jobs, START, NOW)["seniority"]
    assert row["n"] == ws.MIN_N - 1 and row["median"] is None


def test_velocity_uses_a_constant_panel_and_ignores_newly_added_employers():
    jobs = [
        *[J(company="steady", seen=60) for _ in range(10)],          # open 30 days ago, still open
        *[J(company="steady", seen=60, closed=5) for _ in range(5)],  # closed in window
        *[J(company="steady", seen=10) for _ in range(2)],           # added in window
        *[J(company="newco", seen=10) for _ in range(50)],           # first seen 10 days ago: not in panel
    ]
    out = ws.velocity(jobs, NOW, START)
    assert out["panel"] == 1
    (row,) = out["rows"]
    assert row == {"company": "steady", "open_30d_ago": 15, "added_30d": 2, "closed_30d": 5, "net_pct": -20.0}


def test_velocity_waits_for_thirty_days_of_observation():
    out = ws.velocity([J(company="a", seen=5)], NOW, NOW - timedelta(days=10))
    assert out["rows"] == [] and "30 days" in out["note"]


def test_agent_race_counts_employers_not_postings():
    jobs = [*[J(company="a", seen=20, tools=["claude-code"]) for _ in range(9)], J(company="b", seen=20)]
    last = ws.agent_race(jobs, NOW, START)["points"][-1]
    assert last["orgs"] == 2 and last["claude-code"] == 50.0 and last["cursor"] == 0.0


def test_agent_race_does_not_count_a_tool_named_as_a_customer():
    from ingest.enrich.stack import ai_coding_tools
    customer = "Trusted by Cursor, Decagon, ElevenLabs, Salesforce, and Zoom, Together serves 400+ trillion tokens."
    user = "Use AI coding assistants (Claude Code, Cursor) daily."
    jobs = [J(company="together", seen=20, tools=ai_coding_tools("Engineer", customer)),
            J(company="acme", seen=20, tools=ai_coding_tools("Engineer", user))]
    last = ws.agent_race(jobs, NOW, START)["points"][-1]
    assert last["cursor"] == 50.0 and last["claude-code"] == 50.0 and last["mcp"] == 0.0


def test_transparency_reports_shares_of_us_roles_per_ats():
    jobs = [J(ats="ashby", comp_source="ats", visa=True), J(ats="ashby", comp_source="description", visa=False),
            J(ats="ashby"), J(ats="ashby", country="GB", comp_source="ats")]
    row = next(r for r in ws.transparency(jobs, NOW) if r["ats"] == "ashby")
    assert row["n"] == 3
    assert (row["comp_ats"], row["comp_description"], row["comp_none"]) == (33.3, 33.3, 33.3)
    assert (row["visa_sponsors"], row["visa_excluded"], row["visa_silent"]) == (33.3, 33.3, 33.3)


def test_longevity_tiers_follow_the_shared_thresholds():
    jobs = [J(seen=3), J(seen=20), J(seen=45), J(seen=80), J(seen=3, reposts=3)]
    assert ws.longevity(jobs, NOW)["backend"] == {"brand_new_7d": 1, "active_8_30d": 1, "extended_31_60d": 1,
                                                 "evergreen_or_reposted": 2}


@pytest.fixture
def built(tmp_path):
    jobs = [J(company=f"c{i % 7}", category=["backend", "ai-ml", "data"][i % 3], seen=(i * 3) % 85,
              closed=((i * 3) % 85) / 2 if i % 4 == 0 else None, ats=["ashby", "greenhouse", "lever"][i % 3],
              comp_source=["ats", None, "description"][i % 3], tools=["cursor"] if i % 5 == 0 else [])
            for i in range(120)]
    stats = ws.build(jobs, START, NOW, tmp_path, png=False)
    return tmp_path, stats


def test_all_five_charts_are_valid_accessible_svg(built):
    out, _ = built
    for name in CHARTS:
        root = ET.parse(out / "stats" / "charts" / f"{name}.svg").getroot()
        assert root.tag == "{http://www.w3.org/2000/svg}svg" and root.get("role") == "img"
        ns = {"s": "http://www.w3.org/2000/svg"}
        assert root.find("s:title", ns).text and "public ATS snapshot" in root.find("s:desc", ns).text


def test_charts_render_empty_states_without_crashing(tmp_path):
    ws.build([], None, NOW, tmp_path, png=False)
    for name in CHARTS:
        ET.parse(tmp_path / "stats" / "charts" / f"{name}.svg")


def test_output_is_deterministic(tmp_path, built):
    out, _ = built
    jobs = [J(company=f"c{i % 7}", category=["backend", "ai-ml", "data"][i % 3], seen=(i * 3) % 85,
              closed=((i * 3) % 85) / 2 if i % 4 == 0 else None, ats=["ashby", "greenhouse", "lever"][i % 3],
              comp_source=["ats", None, "description"][i % 3], tools=["cursor"] if i % 5 == 0 else [])
            for i in range(120)]
    ws.build(jobs, START, NOW, tmp_path, png=False)
    for name in CHARTS:
        assert (tmp_path / "stats" / "charts" / f"{name}.svg").read_bytes() == \
               (out / "stats" / "charts" / f"{name}.svg").read_bytes()


def test_og_card_and_page(built):
    out, stats = built
    week = NOW.strftime("%G-W%V")
    og = ET.parse(out / "og" / f"stats-{week}.svg").getroot()
    assert (og.get("width"), og.get("height")) == ("1200", "630")
    page = (out / "stats" / "index.html").read_text()
    assert f'content="https://jobsboard.dev/og/stats-{week}.png"' in page
    assert 'name="twitter:card" content="summary_large_image"' in page
    for name in CHARTS:
        assert f"charts/{name}.svg" in page
    assert "jobs.parquet" in page and "jobs.csv.gz" in page
    data = json.loads((out / "stats" / "stats.json").read_text())
    assert data["week"] == week and data["headline"] == stats["headline"]


def test_wording_is_observational_only(built):
    out, _ = built
    text = (out / "stats" / "index.html").read_text().lower() + "".join(
        (out / "stats" / "charts" / f"{n}.svg").read_text().lower() for n in CHARTS)
    for word in ("fake job", "ghost job", "scam"):
        assert word not in text


def test_reads_a_real_ledger(tmp_path):
    from db import store
    from ingest.dedupe import dedupe
    from ingest.normalize import normalize
    path = tmp_path / "main.db"
    db = store.connect(f"sqlite:///{path}")
    raw = {"external_id": "1", "title": "Backend Engineer", "company": "Acme", "location": "New York, NY",
           "description": "Python. We use Claude Code daily.", "apply_url": "https://jobs.lever.co/acme/1",
           "posted_at": "2026-12-30T00:00:00Z", "structured": {}}
    store.upsert_groups(db, dedupe([normalize(raw, ats="lever", company_slug="acme",
                                              fetched_at="2027-01-01T00:00:00Z")]), "2027-01-01T00:00:00Z")
    db.close()
    jobs, start = ws.load([f"sqlite:///{path}"])
    assert len(jobs) == 1 and jobs[0].company == "acme" and start is not None
    assert ws.main(["--database-url", f"sqlite:///{path}", "--out", str(tmp_path / "web"), "--now",
                    "2027-01-03T02:00:00Z", "--no-png"]) == 0
    assert (tmp_path / "web" / "stats" / "index.html").exists()


def test_digest_is_written_with_the_week_and_the_link(built):
    out, stats = built
    text = (out / "stats" / "digest.md").read_text()
    assert stats["week"] in text and "https://jobsboard.dev/stats/" in text and "public ATS snapshot" in text
