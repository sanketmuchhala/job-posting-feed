import subprocess
import sys
from pathlib import Path

import pytest

from ingest import roster
from ingest.base import Company
from ingest.config import DEFAULT_PATH, load_companies

ROOT = Path(__file__).resolve().parents[1]
HEADER = ",".join(roster.FIELDS) + "\n"


def write(tmp_path, *lines):
    p = tmp_path / "companies.csv"
    p.write_text(HEADER + "".join(line + "\n" for line in lines))
    return p


def test_shipped_roster_is_valid_and_keeps_every_yaml_board():
    rows = roster.read(roster.DEFAULT_CSV)
    assert roster.validate(rows) == []
    csv_boards = {(c.ats, c.slug.lower(), c.board) for c in load_companies(roster.DEFAULT_CSV)}
    yaml_boards = {(c.ats, c.slug.lower(), c.board) for c in load_companies(DEFAULT_PATH)}
    assert yaml_boards <= csv_boards  # migrating to CSV dropped nothing
    assert all(r.careers_url.startswith("https://") for r in rows)


def test_pipeline_reads_the_csv_by_default():
    assert {c.key for c in load_companies()} == {r.company_slug for r in roster.read(roster.DEFAULT_CSV)}


def test_validate_reports_each_problem(tmp_path):
    rows = roster.read(write(
        tmp_path,
        "acme,Acme,greenhouse,acme,A,fintech,https://job-boards.greenhouse.io/acme,",
        "acme,Acme 2,lever,acme2,A,fintech,,",                   # duplicate slug
        "acme-gh,Acme GH,greenhouse,ACME,B,fintech,,",           # duplicate board (case-insensitive)
        "Bad Slug,X,greenhouse,x,A,fintech,,",                   # slug format
        "y,Y,monster,y,A,fintech,,",                             # provider not allowed
        "z,Z,greenhouse,z,C,fintech,,",                          # tier
        "w,W,greenhouse,w,A,biotech,,",                          # sector
        "v,V,workday,v,A,other,,",                               # workday token shape
        "u,U,greenhouse,u,A,other,http://example.com,",          # https only
    ))
    errors = "\n".join(roster.validate(rows))
    for needle in ("duplicate company_slug", "duplicate board", "lowercase", "monster", "tier must be",
                   "biotech", "valid workday token", "must be https"):
        assert needle in errors, needle


def test_bad_header_is_refused(tmp_path):
    p = tmp_path / "companies.csv"
    p.write_text("slug,name\nacme,Acme\n")
    with pytest.raises(ValueError, match="header"):
        roster.read(p)


def test_workday_token_round_trips():
    row = roster.Row("nvidia", "NVIDIA", "workday", "nvidia/wd5/NVIDIAExternalCareerSite", "A", "ai-infra")
    c = roster.to_company(row)
    assert (c.ats, c.slug, c.board, c.key) == ("workday", "nvidia", "wd5/NVIDIAExternalCareerSite", "nvidia")
    assert roster.to_row(c).board_token == row.board_token
    assert roster.careers_url("workday", row.board_token) == "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"


def test_tier_b_is_sharded_across_four_hours():
    boards = [Company("greenhouse", f"b{i}", f"B{i}", tier="B") for i in range(40)] + [
        Company("greenhouse", "a", "A", tier="A")]
    seen = []
    for hour in range(4):
        due = roster.due(boards, hour)
        assert any(c.slug == "a" for c in due)  # tier A every hour
        seen += [c.slug for c in due if c.tier == "B"]
    assert sorted(seen) == sorted(f"b{i}" for i in range(40))  # every B board exactly once per 4 hours
    assert roster.due(boards, 4) == roster.due(boards, 0)
    assert len(roster.due(boards, None)) == 41


@pytest.mark.parametrize("industry,sector", [
    ("Artificial intelligence", "ai-infra"), ("Semiconductors", "ai-infra"), ("Cybersecurity", "cybersecurity"),
    ("Payments", "fintech"), ("Developer tools", "devtools"), ("Databases", "cloud-data"),
    ("Streaming", "consumer"), ("HR software", "enterprise-saas"), ("Health insurance", "other"),
])
def test_sector_rules(industry, sector):
    assert roster.sector_for(industry) == sector


def test_validate_cli_format_only(tmp_path):
    good = write(tmp_path, "acme,Acme,greenhouse,acme,A,fintech,,")
    run = subprocess.run([sys.executable, "scripts/validate_companies.py", str(good)], cwd=ROOT,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    bad = write(tmp_path, "acme,Acme,greenhouse,acme,A,fintech,,", "acme,Acme,lever,acme,A,fintech,,")
    run = subprocess.run([sys.executable, "scripts/validate_companies.py", str(bad)], cwd=ROOT,
                         capture_output=True, text=True)
    assert run.returncode == 1 and "duplicate company_slug" in run.stdout


def test_bootstrap_parsers_ignore_unverified_and_unknown_rows():
    sys.path.insert(0, str(ROOT / "scripts"))
    import bootstrap_companies as b

    tolara = "company,token,platform,status,last_checked,notes\nA,a,greenhouse,verified,,\nB,b,ashby,dead,,\n"
    assert [(c.provider, c.token) for c in b.parse("tolara-atlas", tolara)] == [("greenhouse", "a")]
    pupila = '{"_comment": "x", "lever": ["acme", {"slug": "beta", "name": "Beta"}]}'
    assert [(c.provider, c.token, c.name) for c in b.parse("pupila", pupila)] == [
        ("lever", "acme", "acme"), ("lever", "beta", "Beta")]
    rows = [roster.Row(f"c{i}", f"C{i}", "greenhouse", f"c{i}") for i in range(200)]
    b.retier(rows, {f"greenhouse:c{i}": i for i in range(200)})
    assert sum(r.tier == "A" for r in rows) == b.TIER_A_SIZE
    assert next(r for r in rows if r.company_slug == "c199").tier == "A"
    assert next(r for r in rows if r.company_slug == "c0").tier == "B"


def test_hourly_shards_cover_every_tier_b_board_and_tier_a_every_hour():
    import inspect

    from ingest import cycle
    from ingest.base import Company
    a = Company("greenhouse", "alpha", "Alpha", tier="A")
    bs = [Company("greenhouse", f"b{i}", f"B{i}", tier="B") for i in range(40)]
    for h in range(24):
        due = roster.due([a, *bs], h)
        assert a in due and 0 < len(due) - 1 < len(bs)
    assert {c.slug for h in range(4) for c in roster.due(bs, h)} == {c.slug for c in bs}
    assert "roster.due(load_companies(), None if all_boards else now().hour)" in inspect.getsource(cycle.run_cycle)
