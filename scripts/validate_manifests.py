"""Check the agent-discovery and registry manifests (CI).

    uv run python scripts/validate_manifests.py

Fails when a committed file differs from ingest/manifests.py, a JSON file does not parse, the server
names disagree, server.json's description is over 100 characters or has packages, gemini-extension.json
does not use httpUrl, or LICENSE is not MIT.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest import manifests as m  # noqa: E402


def problems() -> list[str]:
    out = []
    for path, text in m.files().items():
        rel = path.relative_to(m.ROOT)
        if not path.is_file():
            out.append(f"{rel}: missing (run python -m ingest.manifests)")
            continue
        if path.read_text() != text:
            out.append(f"{rel}: differs from ingest/manifests.py (run python -m ingest.manifests)")
        if path.suffix == ".json" or path.name == "server-card":
            try:
                json.loads(path.read_text())
            except ValueError as e:
                out.append(f"{rel}: invalid JSON: {e}")
    try:
        server = json.loads((m.ROOT / "server.json").read_text())
        cards = [json.loads((m.WEB / p).read_text()) for p in m.SERVER_CARD_PATHS]
        catalogs = [(m.WEB / p).read_text() for p in m.CATALOG_PATHS]
        gemini = json.loads((m.ROOT / "gemini-extension.json").read_text())
    except (OSError, ValueError) as e:
        return [*out, f"cannot read manifests: {e}"]
    if server.get("name") != m.NAME or any(c.get("name") != m.NAME for c in cards):
        out.append(f"server name must be {m.NAME} in server.json and every server card")
    if len({json.dumps(c, sort_keys=True) for c in cards}) != 1:
        out.append("the three server cards are not identical")
    if len(set(catalogs)) != 1:
        out.append("ai-catalog.json and ard.json are not identical")
    if len(server.get("description", "")) > 100:
        out.append(f"server.json description is {len(server['description'])} chars (max 100)")
    if "packages" in server:
        out.append("server.json must not declare packages (remote-only server)")
    if server.get("remotes", [{}])[0].get("type") != "streamable-http":
        out.append("server.json remotes[0].type must be streamable-http")
    srv = gemini.get("mcpServers", {}).get("jobsboard", {})
    if "httpUrl" not in srv or "url" in srv:
        out.append("gemini-extension.json must use mcpServers.jobsboard.httpUrl (never url)")
    lic = m.ROOT / "LICENSE"
    if not lic.is_file() or not lic.read_text().startswith("MIT License"):
        out.append("LICENSE must be the MIT license")
    for name in ("AGENTS.md", "CLAUDE.md"):
        if not (m.ROOT / name).is_file():
            out.append(f"{name} missing")
    if (m.ROOT / "AGENTS.md").is_file() and len((m.ROOT / "AGENTS.md").read_text().splitlines()) >= 100:
        out.append("AGENTS.md must stay under 100 lines")
    robots = (m.WEB / "robots.txt").read_text() if (m.WEB / "robots.txt").is_file() else ""
    if "Content-Signal:" not in robots or "Sitemap: https://jobsboard.dev/sitemap.xml" not in robots:
        out.append("robots.txt needs Content-Signal and Sitemap lines")
    return out


def main() -> int:
    found = problems()
    for p in found:
        print("FAIL", p)
    print("manifests ok" if not found else f"{len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
