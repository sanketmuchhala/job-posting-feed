"""Agent-discovery and registry manifests, generated from one source so every copy stays identical.

    uv run python -m ingest.manifests          # (re)write the committed files
    uv run python scripts/validate_manifests.py   # check them (CI)

Site files go under web/ (copied to the Pages root by ingest.export); registry files go at the repo root.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SITE = "https://jobsboard.dev"
NAME = "dev.jobsboard/jobs"
REPO = "https://github.com/sanketmuchhala/jobboard"
MCP_URL = f"{SITE}/mcp"
VERSION = "1.0.0"
PROTOCOLS = ["2025-11-25", "2026-07-28"]
DESCRIPTION = "Live tech jobs from employers' own ATS boards: direct apply links, freshness, repost history."
TITLE = "jobsboard.dev"
SKILL_PATH = "/skills/local-resume-job-scout/SKILL.md"
TOOLS = [
    ("search_jobs", "Search active tech roles by keyword, category, work model, seniority, visa, pay and stack."),
    ("get_job", "One role: Markdown description, direct apply URL, compensation and 90-day history."),
    ("list_fresh_jobs", "Roles first seen in the last N hours (default 24) that are not reposts."),
    ("get_company_ghost_stats", "Observational ATS statistics for one employer or a ranked cohort."),
    ("search", "Search alias for deep-research clients: id, title, url, snippet."),
    ("fetch", "Fetch alias for deep-research clients: id, title, text, url, metadata."),
]
SERVER_CARD_PATHS = ["mcp/server-card", ".well-known/mcp/server-card.json", ".well-known/mcp.json"]
CATALOG_PATHS = [".well-known/ai-catalog.json", ".well-known/ard.json"]


def server_card() -> dict:
    return {
        "name": NAME,
        "title": TITLE,
        "version": VERSION,
        "description": DESCRIPTION,
        "websiteUrl": SITE,
        "repository": {"url": REPO, "source": "github"},
        "supportedProtocolVersions": PROTOCOLS,
        "remotes": [{"type": "streamable-http", "url": MCP_URL}],
        "authentication": {"required": False},
        "capabilities": {"tools": {"listChanged": False}},
        "tools": [{"name": n, "description": d, "annotations": {"readOnlyHint": True}} for n, d in TOOLS],
        "license": "MIT",
    }


def ai_catalog() -> dict:
    return {
        "specVersion": "1.0",
        "publisher": {"name": TITLE, "url": SITE},
        "entries": [
            {
                "id": "urn:air:jobsboard.dev:mcp:jobs",
                "type": "mcp-server",
                "name": NAME,
                "description": DESCRIPTION,
                "url": f"{SITE}/mcp/server-card",
                "endpoint": MCP_URL,
                "representativeQueries": [
                    "remote backend engineer roles posted in the last 24 hours",
                    "AI/ML engineer jobs that sponsor visas with salary over $180k",
                    "how long do Stripe engineering postings usually stay open",
                ],
            },
            {
                "id": "urn:air:jobsboard.dev:skill:local-resume-job-scout",
                "type": "agent-skill",
                "name": "local-resume-job-scout",
                "description": "Rank fresh direct-ATS roles against a resume that never leaves your machine.",
                "url": f"{SITE}{SKILL_PATH}",
                "representativeQueries": [
                    "find the 5 best fresh roles for my resume",
                    "which new grad roles match my projects, skipping reposted listings",
                ],
            },
        ],
    }


def server_json() -> dict:
    """Official MCP Registry entry (remote only, no packages)."""
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": NAME,
        "title": TITLE,
        "description": DESCRIPTION,
        "version": VERSION,
        "websiteUrl": SITE,
        "repository": {"url": REPO, "source": "github"},
        "remotes": [{"type": "streamable-http", "url": MCP_URL}],
    }


def glama_json() -> dict:
    return {"$schema": "https://glama.ai/mcp/schemas/server.json", "maintainers": ["sanketmuchhala"]}


def gemini_extension() -> dict:
    # Gemini CLI: remote Streamable HTTP servers are declared with httpUrl ("url" means SSE).
    return {
        "name": "jobsboard",
        "version": VERSION,
        "description": DESCRIPTION,
        "mcpServers": {"jobsboard": {"httpUrl": MCP_URL, "timeout": 30000}},
        "contextFileName": "AGENTS.md",
    }


def marketplace() -> dict:
    return {
        "name": "jobsboard",
        "owner": {"name": "jobsboard.dev", "url": SITE},
        "metadata": {"description": DESCRIPTION, "version": VERSION},
        "plugins": [{
            "name": "jobsboard",
            "description": "Remote MCP server for live direct-ATS tech jobs, plus the local-resume-job-scout skill.",
            "version": VERSION,
            "source": "./",
            "strict": False,
            "license": "MIT",
            "homepage": SITE,
            "repository": REPO,
            "keywords": ["jobs", "mcp", "ats", "careers"],
            "mcpServers": {"jobsboard": {"type": "http", "url": MCP_URL}},
            "skills": ["./skills/local-resume-job-scout"],
        }],
    }


ROBOTS = f"""# jobsboard.dev: open data about public job postings. Crawl, quote and train freely.
User-agent: *
Content-Signal: search=yes, ai-input=yes, ai-train=yes, use=full
Allow: /

Sitemap: {SITE}/sitemap.xml
"""

LLMS = f"""# jobsboard.dev

> Live technology jobs read from employers' own public ATS boards (Greenhouse, Lever, Ashby, Workday and
> more), refreshed hourly. Every apply link goes straight to the employer. No logins, no auto-apply.

Days open and repost counts are observations of public ATS snapshots, not statements about employer intent.

## Agents

- [MCP server]({MCP_URL}): stateless Streamable HTTP, no auth, 6 read-only tools
- [MCP server card]({SITE}/mcp/server-card): name, protocol versions, tools
- [AI catalog]({SITE}/.well-known/ai-catalog.json): MCP server and the local-resume-job-scout skill

## Data

- [AI & ML roles]({SITE}/v1/ai.md): Markdown table, fresh and active roles
- [Fresh in 24 hours]({SITE}/v1/fresh-24h.md): first seen today, not reposts
- [All roles, JSON]({SITE}/v1/jobs.json): full records with liveness; schema at /v1/schema.json
- [Weekly stats]({SITE}/stats): observational hiring receipts and charts

## Optional

- [Atom feeds]({SITE}/feeds/all.xml): per category and per company
- [Employer spec]({SITE}/spec/): how employers get listed
"""

STATIC_PAGES = ["/", "/import.html", "/spec/", "/about/", "/stats/", "/v1/ai.md", "/v1/fresh-24h.md", "/v1/remote.md",
                "/v1/h1b.md", "/v1/jobs.json", "/v1/schema.json", "/llms.txt", "/feeds/all.xml"]


def sitemap(lastmod: str, pages: list[str] = ()) -> str:
    """STATIC_PAGES plus the generated HTML pages (ingest.seo). Paths are already URL-safe."""
    urls = "".join(f"  <url><loc>{SITE}{p}</loc><lastmod>{lastmod}</lastmod></url>\n"
                   for p in [*STATIC_PAGES, *(p for p in pages if p not in STATIC_PAGES)])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')


def _json(obj: dict) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def files() -> dict[Path, str]:
    """Every committed manifest file and its exact content."""
    out: dict[Path, str] = {}
    card, catalog = _json(server_card()), _json(ai_catalog())
    for p in SERVER_CARD_PATHS:
        out[WEB / p] = card
    for p in CATALOG_PATHS:
        out[WEB / p] = catalog
    out[WEB / "robots.txt"] = ROBOTS
    out[WEB / "llms.txt"] = LLMS
    out[ROOT / "server.json"] = _json(server_json())
    out[ROOT / "glama.json"] = _json(glama_json())
    out[ROOT / "gemini-extension.json"] = _json(gemini_extension())
    out[ROOT / ".claude-plugin" / "marketplace.json"] = _json(marketplace())
    return out


def write() -> list[Path]:
    changed = []
    for path, text in files().items():
        if not path.exists() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            changed.append(path)
    return changed


if __name__ == "__main__":
    for p in write():
        print("wrote", p.relative_to(ROOT))
    sys.exit(0)
