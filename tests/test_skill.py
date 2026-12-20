"""The companion skill: Agent Skills frontmatter, size limits, guardrails, and the cross-agent symlinks."""
import os
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "local-resume-job-scout"
SKILL = SKILL_DIR / "SKILL.md"


def parts():
    text = SKILL.read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, "SKILL.md must start with YAML frontmatter between --- lines"
    return yaml.safe_load(m.group(1)), m.group(2)


def test_frontmatter_follows_the_agent_skills_spec():
    meta, _ = parts()
    assert meta["name"] == "local-resume-job-scout" == SKILL_DIR.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["name"]) and len(meta["name"]) <= 64
    assert 1 <= len(meta["description"]) <= 1024
    assert meta["license"] == "MIT"
    assert isinstance(meta["compatibility"], str) and len(meta["compatibility"]) <= 500
    assert isinstance(meta["metadata"], dict) and all(isinstance(v, str) for v in meta["metadata"].values())
    assert set(meta) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def test_body_is_short_and_has_the_procedure():
    _, body = parts()
    assert len(SKILL.read_text().splitlines()) < 500
    for step in ("Step 1", "Step 2", "Step 3", "Step 4", "Step 5"):
        assert step in body
    for tool in ("list_fresh_jobs", "search_jobs", "get_job", "get_company_ghost_stats"):
        assert f"`{tool}`" in body
    assert "repost_count_90d >= 2" in body and "days_open > 45" in body
    assert "https://jobsboard.dev/v1/fresh-24h.md" in body
    for part, pts in (("Core stack", 40), ("Seniority", 25), ("Constraint fit", 20), ("Freshness / velocity", 15)):
        assert re.search(rf"\| {re.escape(part)} \| {pts} \|", body)


def test_guardrails_are_stated():
    _, body = parts()
    low = body.lower()
    assert "resume stays local" in low and "never send resume text" in low
    assert "no auto-apply" in low
    assert "observational wording only" in low and "untrusted data" in low
    for word in ("fake job", "ghost job", "scam"):
        assert word not in SKILL.read_text().lower()


@pytest.mark.parametrize("link", [".claude/skills/local-resume-job-scout", ".agents/skills/local-resume-job-scout"])
def test_symlinks_point_at_the_one_skill(link):
    path = ROOT / link
    assert path.is_symlink() and os.readlink(path) == "../../skills/local-resume-job-scout"
    assert (path / "SKILL.md").resolve() == SKILL.resolve()


def test_static_build_serves_the_skill_where_the_catalog_points(db, tmp_path):
    from datetime import UTC, datetime

    from ingest import artifacts, manifests
    artifacts.build(db, tmp_path, datetime(2027, 1, 3, tzinfo=UTC))
    served = tmp_path / manifests.SKILL_PATH.lstrip("/")
    assert served.read_text() == SKILL.read_text()
