"""Phase 1.3 deterministic classifiers: stack tags, AI coding tools, blueprint field mapping, JD Markdown."""

import json

import pytest

from ingest.enrich import enrich
from ingest.enrich.stack import TAGS, ai_coding_tools, stack_tags
from ingest.normalize import html_to_text
from ingest.public import category, compensation, jd_markdown, record, seniority, shard_path, visa
from tests.conftest import NOW


def test_greenhouse_double_escaped_html_is_unescaped_before_tags_are_stripped():
    raw = "&lt;p&gt;Build &amp;amp; ship &lt;strong&gt;APIs&lt;/strong&gt;&lt;/p&gt;"
    assert html_to_text(raw) == "Build & ship APIs"


def test_dictionary_has_over_250_tags():
    assert len(TAGS) >= 250


def test_stack_tags_whole_words_and_context():
    d = ("You'll write backend services in Go and Python, deploy on Kubernetes (k8s) in AWS, and use "
         "PostgreSQL, Redis and Kafka. Frontend in React with TypeScript.")
    tags = stack_tags("Senior Software Engineer", d)
    for t in ("golang", "python", "kubernetes", "aws", "postgresql", "redis", "kafka", "react", "typescript"):
        assert t in tags, t


@pytest.mark.parametrize("text", [
    "Our go to market team is growing.",            # "go" is not Go
    "We value swift delivery and rest on Fridays.",  # swift / rest
    "Spring internship for R&D students.",          # spring / R
    "Digital nomad friendly; at the helm of growth.",
    "Java the coffee shop downtown is nice.",       # ambiguous tag without a technical context
])
def test_stack_tags_ignore_everyday_words(text):
    assert stack_tags("Marketing Manager", text) == []


def test_ai_coding_tools_detection():
    d = "You'll pair with Claude Code and Cursor daily, use GitHub Copilot, and build MCP servers for agents."
    assert ai_coding_tools("Engineer", d) == ["claude-code", "cursor", "github-copilot", "mcp"]
    assert ai_coding_tools("Engineer", "We migrated from OpenAI Codex to Codex CLI.") == ["codex"]


@pytest.mark.parametrize("text", [
    "Paginate results with a database cursor.",
    "Use a SQL cursor to stream rows.",
    "Move the mouse cursor over the chart.",
    "Use a pagination cursor for the API.",
    "Microsoft MCP certification preferred.",       # MCP without an AI context
    "Microsoft MCP certification and experience with AI tools preferred.",  # the certification, AI words nearby
    "Our MCP (multi-chip package) team designs AI accelerators.",
    # Real 2026 job-description phrases: a tool named in a customer list is not a requirement to use it.
    "Trusted by Cursor, Decagon, ElevenLabs, Salesforce, and Zoom, Together serves 400+ trillion tokens a month.",
    "Temporal provides a reliable foundation powering AI leaders such as OpenAI, NVIDIA, Cursor, Lovable, and others.",
    "These customers join a base of AI innovators and global brands such as Meta, Cursor, Sony, and Tesla.",
    "Our customers, who are the fastest growing AI companies in the world like Cursor, Lovable, and Notion.",
    # MCP far from any AI or integration word: descriptions without sentence breaks used to count the whole page.
    "We run MCP " + "and keep the office plants watered " * 6 + "while the AI team ships models",
])
def test_ai_coding_tools_negative_cases(text):
    assert ai_coding_tools("Engineer", text) == []


@pytest.mark.parametrize("text, tools", [
    # Real 2026 phrasing; each must still count.
    ("Experience building agent tooling, MCP integrations, or agent-driven pipelines is a strong plus.", ["mcp"]),
    ("Experience with AI frameworks and tools, open standards such as MCP, A2A, multi-tenant security.", ["mcp"]),
    ("Experience building AI integrations, including MCP tools.", ["mcp"]),
    ("2+ years working on AI based implementations including RAG, MCP, Context engineering etc.", ["mcp"]),
    ("Create secure, least-privilege Model Context Protocol tools across core systems.", ["mcp"]),
    ("Support the customer building with Claude Code on mission programs.", ["claude-code"]),
    ("Our customers use tools like Cursor and Claude Code every day.", ["claude-code", "cursor"]),
    ("Use AI coding assistants (Claude, Cursor, GitHub Copilot) as primary engineering accelerators.",
     ["cursor", "github-copilot"]),
])
def test_ai_coding_tools_positive_cases(text, tools):
    assert ai_coding_tools("Engineer", text) == tools


def test_enrichment_stores_tags_as_json():
    e = enrich("ML Engineer", "Remote", "We train models with PyTorch and use Claude Code.", {})
    assert "pytorch" in json.loads(e["stack_tags"]) and json.loads(e["ai_coding_tools"]) == ["claude-code"]


@pytest.mark.parametrize("top,sub,expected", [
    ("ai", "machine-learning-engineer", "ai-ml"), ("software-engineering", "backend-engineer", "backend"),
    ("software-engineering", "frontend-engineer", "frontend"), ("software-engineering", "full-stack-engineer",
                                                                "fullstack"),
    ("software-engineering", "ios-engineer", "mobile"), ("cloud-devops", "site-reliability-engineer",
                                                          "infra-devops"),
    ("cybersecurity", "security-engineer", "security"), ("data", "data-engineer", "data"),
    ("software-engineering", "software-engineer", "other"), (None, None, "other"),
])
def test_category_mapping(top, sub, expected):
    assert category(top, sub) == expected


@pytest.mark.parametrize("level,title,expected", [
    ("unknown", "Software Engineer", None),          # never guess
    ("intern", "Software Engineering Intern", "intern"),
    ("entry", "Software Engineer, New Grad 2027", "new_grad"),
    ("entry", "Software Engineer I", "junior"),
    ("senior", "Senior Backend Engineer", "senior"), ("staff", "Staff Engineer", "staff"),
    ("principal", "Principal Engineer", "principal"), ("manager", "Engineering Manager", "manager"),
    ("director", "Director of Engineering", "director"), ("executive", "VP Engineering", "director"),
    ("lead", "Tech Lead", None), ("unknown", "Junior Developer", "junior"),
])
def test_seniority_mapping(level, title, expected):
    assert seniority(level, title) == expected


def test_visa_and_compensation_mapping():
    assert (visa("yes"), visa("no"), visa("conditional"), visa("unknown")) == (True, False, None, None)
    ats = compensation(180000, 220000, "USD", "year", "ashby_compensation")
    assert ats["source"] == "ats" and ats["min_usd"] == 180000
    text = compensation(60, 80, "USD", "hour", "description_range")
    assert text["source"] == "description" and text["min_usd"] is None  # hourly is not an annual figure
    assert compensation(None, None, None, None, None) is None
    eur = compensation(70000, 90000, "EUR", "year", "recruitee_salary")
    assert eur["min_usd"] is None and eur["currency"] == "EUR"  # never converted


def test_jd_markdown_strips_legal_footer_and_caps_length():
    desc = "\n".join(["About the role", "• Build APIs", "- Own on-call"] + ["Responsibility line. " * 8] * 60 + [
        "Acme is an equal opportunity employer without regard to race.",
        "We provide reasonable accommodations.", "E-Verify participant."])
    md = jd_markdown(desc)
    assert md.startswith("About the role\n\n- Build APIs\n\n- Own on-call")
    assert len(md) <= 4000 and "truncated" in md
    assert "equal opportunity" not in md.lower() and "e-verify" not in md.lower()
    short = jd_markdown("Do things.\nWe are an Equal Employment Opportunity employer.")
    assert short == "Do things."


@pytest.mark.parametrize("total", [3950, 3990, 3998, 3999, 4000, 4001, 4002, 4046, 4047, 4048, 4100, 4500])
@pytest.mark.parametrize("shape", ["paragraphs", "one_paragraph", "bullets", "no_spaces"])
def test_jd_markdown_never_exceeds_4000_characters(total, shape):
    """Boundary sweep 3,950-4,500: the note is counted in the limit, and text that fits is never truncated."""
    from ingest.public import TRUNCATED
    if shape == "paragraphs":
        unit = "Build reliable services. " * 4
        desc = "\n".join([unit.strip()] * (total // len(unit) + 1))
    elif shape == "one_paragraph":
        desc = "We build things. " * (total // 17 + 1)
    elif shape == "bullets":
        desc = "\n".join(["• Own the on-call rotation for payments"] * (total // 40 + 1))
    else:
        desc = "x" * total
    desc = desc[:total] if shape != "bullets" else desc
    md = jd_markdown(desc)
    assert len(md) <= 4000
    if len("\n\n".join(p.strip() for p in desc.splitlines() if p.strip())) <= 4000 and shape != "bullets":
        assert TRUNCATED not in md
    if TRUNCATED in md:
        assert md.endswith(TRUNCATED) and len(md) > 3000  # cut near the limit, not emptied


def test_jd_markdown_keeps_the_head_of_a_single_long_paragraph():
    """A description with no line breaks used to come back as the note alone."""
    from ingest.public import TRUNCATED
    md = jd_markdown("You will design APIs for payments. " * 200)
    assert md.startswith("You will design APIs for payments.") and md.endswith(TRUNCATED)
    assert 3800 < len(md) <= 4000
    head = md[:-len(TRUNCATED)].rstrip()
    assert head.endswith("payments.")  # cut at a sentence end


def test_public_record_shape_and_shards():
    row = {"ats": "ashby", "company_slug": "linear", "external_id": "9f82", "company": "Linear",
           "title": "Senior Backend Engineer, Sync Engine", "apply_url": "https://jobs.ashbyhq.com/linear/9f82",
           "location": "Remote (US)", "country": "US", "work_mode": "remote", "seniority": "senior",
           "category": "software-engineering", "subcategory": "backend-engineer", "salary_min": 210000,
           "salary_max": 255000, "salary_currency": "USD", "salary_period": "year",
           "salary_source": "ashby_compensation",
           "visa_sponsorship": "unknown", "stack_tags": '["typescript"]', "ai_coding_tools": "[]",
           "posted_at": None, "first_seen_at": "2027-01-01T06:00:00Z", "last_seen_at": "2027-01-02T12:00:00Z",
           "repost_count_90d": 0, "status": "active", "lineage_id": "a7e41d90c3b28f10"}
    r = record(row, NOW)
    assert r["canonical_id"] == "ashby:linear:9f82" and r["category"] == "backend" and r["seniority"] == "senior"
    assert r["compensation"]["min_usd"] == 210000 and r["visa_sponsorship"] is None
    assert r["liveness"] == {"status": "open", "first_seen_at": "2027-01-01T06:00:00Z",
                             "last_verified_at": "2027-01-02T12:00:00Z", "days_open": 1, "repost_count_90d": 0,
                             "staleness_tier": "fresh"}
    p = shard_path(r["canonical_id"])
    assert p.startswith("v1/jobs/") and p.count("/") == 3 and p.endswith(".json")
