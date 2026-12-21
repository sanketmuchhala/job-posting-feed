"""Phase 5: frontend structure, WebMCP (declarative + imperative), Atom discovery, Glama backlink, Origin Trial."""

import base64
import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

from ingest.export import OT_MARKER, origin_trial_tags
from scripts import check_origin_trial as ot

WEB = Path(__file__).resolve().parent.parent / "web"
INDEX = (WEB / "index.html").read_text()
WEBMCP = (WEB / "assets" / "webmcp.js").read_text()


class Tags(HTMLParser):
    VOID = {"meta", "link", "input", "br", "img", "hr", "source", "area", "base", "col", "embed", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack, self.found, self.errors = [], [], []

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, dict(attrs)))
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}>, open: {self.stack[-3:]}")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()


def parse(html):
    p = Tags()
    p.feed(html)
    return p


def test_index_is_well_formed():
    p = parse(INDEX)
    assert p.errors == [] and p.stack == []
    ids = [a["id"] for _, a in p.found if "id" in a]
    assert len(ids) == len(set(ids)), "duplicate ids"


def test_declarative_webmcp_form():
    p = parse(INDEX)
    forms = [a for t, a in p.found if t == "form" and a.get("toolname") == "filter_jobs_ui"]
    assert len(forms) == 1
    form = forms[0]
    assert form.get("tooldescription") and "toolautosubmit" in form
    # every named field inside the form describes itself
    body = INDEX[INDEX.index('<form id="board-form"'):INDEX.index("</form>")]
    fields = parse(body).found
    named = [a for t, a in fields if t in ("input", "select", "textarea") and a.get("name")]
    assert {a["name"] for a in named} == {"q", "sort", "category", "seniority", "work_mode", "visa", "posted_within",
                                          "hide_stalled"}
    for a in named:
        assert 0 < len(a.get("toolparamdescription", "")) <= 150, a


def test_imperative_webmcp_uses_document_model_context_only():
    assert "document.modelContext" in WEBMCP or "doc.modelContext" in WEBMCP
    assert "navigator.modelContext" not in WEBMCP
    assert "registerTool" in WEBMCP and "AbortController" in WEBMCP and "pagehide" in WEBMCP
    assert "waitForToolsUntil" in WEBMCP
    assert 'src="assets/webmcp.js"' in INDEX
    for name in ("jobsboard_search_live", "jobsboard_get_company_pulse"):
        assert f'name: "{name}"' in WEBMCP
    assert WEBMCP.count("readOnlyHint: true, untrustedContentHint: true") == 1  # shared ANNOTATIONS
    assert WEBMCP.count("inputSchema:") == 2 and WEBMCP.count("outputSchema:") == 2
    assert "MAX_CHARS = 1500" in WEBMCP and "signal" in WEBMCP


def test_webmcp_removes_tools_only_by_aborting_their_signal():
    """The spec removes a tool when its registration signal aborts; unregisterTool is not part of it."""
    assert "unregisterTool" not in WEBMCP
    assert re.search(r"registerTool\([^;]*\{ signal: controller\.signal \}\)", WEBMCP)
    assert re.search(r'addEventListener\("pagehide", \(\) => controller\.abort\(\)', WEBMCP)


def test_webmcp_descriptions_fit_the_limits():
    descs = re.findall(r'description:\s*((?:"[^"]*"\s*\+?\s*)+)', WEBMCP)
    assert descs
    for d in descs:
        text = "".join(re.findall(r'"([^"]*)"', d))
        assert len(text) <= 500, text[:60]
    for d in re.findall(r'\{ type: "[^"]+"[^}]*?description: "([^"]*)"', WEBMCP):
        assert len(d) <= 150, d


def test_atom_autodiscovery_links():
    p = parse(INDEX)
    feeds = [a["href"] for t, a in p.found if t == "link" and a.get("type") == "application/atom+xml"]
    assert {"feeds/all.xml", "feeds/ai-ml.xml", "feeds/remote.xml", "feeds/fresh-24h.xml"} <= set(feeds)


def test_glama_backlink_in_footer():
    footer = INDEX[INDEX.index("<footer"):INDEX.index("</footer>")]
    assert 'href="https://glama.ai/mcp/connectors/dev.jobsboard/jobs"' in footer  # the claimed listing


def test_readme_links_the_glama_listing_and_its_score_badge():
    readme = (WEB.parent / "README.md").read_text()
    listing = "https://glama.ai/mcp/connectors/dev.jobsboard/jobs"
    assert f"[![Glama MCP score]({listing}/badges/score.svg)]({listing})" in readme
    assert "Glama score badge: add once" not in readme


def test_agent_commands_live_on_the_import_page_and_observational_note():
    imp = (WEB / "import.html").read_text()
    for cmd in ("curl -sL jobsboard.dev/ai", "claude mcp add --transport http jobsboard https://jobsboard.dev/mcp",
                "npx skills add sanketmuchhala/jobboard"):
        assert cmd in imp and cmd not in INDEX
    low = INDEX.lower()
    for word in ("fake job", "ghost job", "scam"):
        assert word not in low


def test_badge_tooltip_text():
    tier = (WEB / "assets" / "js" / "tier.js").read_text()
    assert "Observed from public ATS snapshots; does not assert hiring intent" in tier
    for label in ("Fresh <7d", "Active", "Extended", "Evergreen / Recycled"):
        assert label in tier


def _token(expiry: datetime, feature="WebMCP", origin="https://jobsboard.dev:443") -> str:
    body = json.dumps({"origin": origin, "feature": feature, "expiry": int(expiry.timestamp())}).encode()
    raw = bytes([3]) + b"\0" * 64 + len(body).to_bytes(4, "big") + body
    return base64.b64encode(raw).decode()


def test_origin_trial_guard_fails_21_days_before_expiry():
    now = datetime(2027, 1, 2, tzinfo=UTC)
    assert ot.check([_token(now + timedelta(days=60))], now) == []
    problems = ot.check([_token(now + timedelta(days=20))], now)
    assert len(problems) == 1 and "renew" in problems[0]
    assert ot.check(["bm90LWEtdG9rZW4="], now)[0].startswith("token 1:")


def test_origin_trial_meta_tags(tmp_path):
    index = tmp_path / "index.html"
    tokens = tmp_path / "t.json"
    index.write_text(f"<head>\n  {OT_MARKER}\n</head>")
    tokens.write_text(json.dumps({"tokens": []}))
    assert origin_trial_tags(index, tokens) == 0 and OT_MARKER not in index.read_text()
    index.write_text(f"<head>\n  {OT_MARKER}\n</head>")
    tok = _token(datetime(2027, 6, 1, tzinfo=UTC))
    tokens.write_text(json.dumps({"tokens": [tok, '"><script>alert(1)</script>']}))
    assert origin_trial_tags(index, tokens) == 1
    html = index.read_text()
    assert f'<meta http-equiv="origin-trial" content="{tok}">' in html and "<script>" not in html


@pytest.mark.parametrize("path", ["index.html", "import.html", "spec/index.html"])
def test_pages_parse_cleanly(path):
    p = parse((WEB / path).read_text())
    assert p.errors == [], p.errors
