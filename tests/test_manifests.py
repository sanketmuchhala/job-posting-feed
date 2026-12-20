"""Phase 3: agent-discovery and registry manifests."""

import json

import pytest

from ingest import manifests as m
from scripts import validate_manifests as v


def test_committed_manifests_are_valid_and_current():
    assert v.problems() == []


def test_names_versions_and_endpoints_agree():
    card, server = m.server_card(), m.server_json()
    assert card["name"] == server["name"] == "dev.jobsboard/jobs"
    assert card["remotes"] == server["remotes"] == [{"type": "streamable-http", "url": "https://jobsboard.dev/mcp"}]
    assert card["supportedProtocolVersions"] == ["2025-11-25", "2026-07-28"]
    assert len(server["description"]) <= 100 and "packages" not in server
    assert [t["name"] for t in card["tools"]] == ["search_jobs", "get_job", "list_fresh_jobs",
                                                  "get_company_ghost_stats", "search", "fetch"]


def test_catalog_entries():
    cat = m.ai_catalog()
    assert cat["specVersion"] == "1.0"
    ids = {e["id"]: e for e in cat["entries"]}
    assert ids["urn:air:jobsboard.dev:mcp:jobs"]["url"] == "https://jobsboard.dev/mcp/server-card"
    skill = ids["urn:air:jobsboard.dev:skill:local-resume-job-scout"]
    assert skill["url"].endswith("/skills/local-resume-job-scout/SKILL.md") and skill["representativeQueries"]


def test_gemini_uses_http_url_not_url():
    srv = m.gemini_extension()["mcpServers"]["jobsboard"]
    assert srv["httpUrl"] == "https://jobsboard.dev/mcp" and "url" not in srv


def test_robots_llms_and_sitemap():
    assert "Content-Signal: search=yes, ai-input=yes, ai-train=yes, use=full" in m.ROBOTS
    assert "Allow: /" in m.ROBOTS
    assert len(m.LLMS.splitlines()) <= 25
    for url in ("/mcp", "/mcp/server-card", "/v1/ai.md", "/v1/fresh-24h.md", "/v1/jobs.json", "/stats"):
        assert f"https://jobsboard.dev{url})" in m.LLMS, url
    import xml.etree.ElementTree as ET
    root = ET.fromstring(m.sitemap("2027-01-02"))
    assert len(root) == len(m.STATIC_PAGES)


def copy_repo(tmp_path, monkeypatch):
    import shutil
    root = tmp_path / "repo"
    shutil.copytree(m.ROOT / "web", root / "web", ignore=shutil.ignore_patterns("tests", "assets"))
    for name in ("LICENSE", "AGENTS.md", "CLAUDE.md", "glama.json", "gemini-extension.json", "server.json"):
        shutil.copy(m.ROOT / name, root / name)
    (root / ".claude-plugin").mkdir()
    shutil.copy(m.ROOT / ".claude-plugin/marketplace.json", root / ".claude-plugin/marketplace.json")
    monkeypatch.setattr(m, "ROOT", root)
    monkeypatch.setattr(m, "WEB", root / "web")
    return root


@pytest.mark.parametrize("mutate,message", [
    (lambda d: d.update(description="x" * 101), "description"),
    (lambda d: d.update(packages=[]), "packages"),
    (lambda d: d.update(name="other/name"), "server name"),
])
def test_validator_catches_bad_server_json(tmp_path, monkeypatch, mutate, message):
    root = copy_repo(tmp_path, monkeypatch)
    server = m.server_json()
    mutate(server)
    (root / "server.json").write_text(json.dumps(server))
    assert any(message in p for p in v.problems())


def test_validator_rejects_gemini_url_key_and_non_mit_license(tmp_path, monkeypatch):
    root = copy_repo(tmp_path, monkeypatch)
    assert v.problems() == []
    ext = m.gemini_extension()
    ext["mcpServers"]["jobsboard"] = {"url": "https://jobsboard.dev/mcp"}
    (root / "gemini-extension.json").write_text(json.dumps(ext))
    (root / "LICENSE").write_text("All rights reserved")
    found = v.problems()
    assert any("httpUrl" in p for p in found) and any("MIT" in p for p in found)
