"""Benchmark harness, with mocked HTTP only: robots.txt is honoured, redirects/status/tokens are counted, no
raw third-party content reaches the results, requests to one host are spaced. Bodies here are written for the tests."""
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "benchmark" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rb = load("run_benchmark")
sr = load("scan_readiness")
rc = load("render_chart")

SECRET = "UNIQUE-THIRD-PARTY-MARKER-7f3a"
MD = ("---\nsource: x\n---\n\n| Company | Role | Apply |\n| :-- | :-- | :-- |\n"
      + "".join(f"| Acme | Engineer {i} {SECRET} | https://jobs.lever.co/acme/{i} |\n" for i in range(12)))
HTML = "<html>" + "".join(f'<a href="/jobs/view/{i}">Job {i} {SECRET}</a>' for i in range(4)) + "</html>"


class WordEncoder:
    """Stands in for tiktoken (no network in tests): one token per whitespace-separated word."""
    def encode(self, text, disallowed_special=()):
        return text.split()


def client(routes):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        for (method, url), resp in routes.items():
            if request.method == method and str(request.url) == url:
                return resp() if callable(resp) else resp
        return httpx.Response(404, text="nope")
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False), calls


ALLOW = httpx.Response(200, text="User-agent: *\nAllow: /\n")
DENY = httpx.Response(200, text="User-agent: *\nDisallow: /jobs\n")
Q = {"id": "q01", "q": "senior backend engineer"}


def test_robots_disallowed_targets_are_never_fetched():
    c, calls = client({("GET", "https://www.example.com/robots.txt"): DENY})
    t = {"id": "big_board", "kind": "html", "url": "https://www.example.com/jobs?q={q}"}
    (r,) = rb.run([t], [Q], c, WordEncoder(), sleep=lambda s: None)
    assert r.status == "robots_disallowed" and r.http_status is None and r.payload_bytes == 0
    assert calls == ["https://www.example.com/robots.txt"]


def test_unconfigured_targets_make_no_request():
    c, calls = client({})
    (r,) = rb.run([{"id": "x", "kind": "mcp", "url": None}], [Q], c, WordEncoder(), sleep=lambda s: None)
    assert r.status == "not_configured" and calls == []


def test_markdown_target_counts_bytes_tokens_jobs_and_ats_links():
    c, _ = client({("GET", "https://jobsboard.dev/robots.txt"): ALLOW,
                   ("GET", "https://jobsboard.dev/v1/ai.md"): httpx.Response(200, text=MD)})
    t = {"id": "jb", "kind": "markdown", "url": "https://jobsboard.dev/v1/ai.md"}
    (r,) = rb.run([t], [Q], c, WordEncoder(), sleep=lambda s: None)
    assert r.status == "ok" and r.http_status == 200
    assert r.payload_bytes == len(MD.encode()) and r.tokens == len(MD.split())
    assert r.jobs_extracted == 12 and r.extraction_success == 1.0 and r.ats_link_share == 1.0


def test_redirect_hops_and_final_host_are_counted():
    c, _ = client({
        ("GET", "https://a.example/robots.txt"): ALLOW,
        ("GET", "https://a.example/search?q=senior+backend+engineer"):
            httpx.Response(302, headers={"location": "https://b.example/s"}),
        ("GET", "https://b.example/s"): httpx.Response(301, headers={"location": "https://c.example/final"}),
        ("GET", "https://c.example/final"): httpx.Response(200, text=HTML),
    })
    t = {"id": "redir", "kind": "html", "url": "https://a.example/search?q={q}"}
    (r,) = rb.run([t], [Q], c, WordEncoder(), sleep=lambda s: None)
    assert r.redirect_hops == 2 and r.final_host == "c.example" and r.jobs_extracted == 4
    assert r.extraction_success == 0.4 and r.ats_link_share == 0.0


def test_auth_and_payment_walls_are_recorded_not_attempted():
    c, calls = client({
        ("GET", "https://m.example/robots.txt"): ALLOW,
        ("POST", "https://m.example/mcp"): httpx.Response(401, text="unauthorized"),
        ("GET", "https://p.example/robots.txt"): ALLOW,
        ("GET", "https://p.example/api?q=senior+backend+engineer"): httpx.Response(402, text="pay"),
    })
    targets = [{"id": "mcp", "kind": "mcp", "method": "POST", "url": "https://m.example/mcp"},
               {"id": "paid", "kind": "json", "url": "https://p.example/api?q={q}"}]
    r1, r2 = rb.run(targets, [Q], c, WordEncoder(), sleep=lambda s: None)
    assert (r1.status, r2.status) == ("http_401", "http_402")
    assert "authentication required" in r1.note and "payment required" in r2.note
    assert r1.jobs_extracted == 0 and calls.count("https://m.example/mcp") == 1


def test_challenge_pages_are_recorded_as_such():
    c, _ = client({("GET", "https://w.example/robots.txt"): ALLOW,
                   ("GET", "https://w.example/j"): httpx.Response(403, text="<div id=px-captcha>")})
    (r,) = rb.run([{"id": "w", "kind": "html", "url": "https://w.example/j"}], [Q], c, WordEncoder(),
                  sleep=lambda s: None)
    assert r.status == "challenge"


def test_mcp_results_are_parsed_from_structured_content():
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"jobs": [
        {"apply_url": f"https://job-boards.greenhouse.io/acme/jobs/{i}", "title": SECRET} for i in range(10)]}}})
    assert len(rb.extract("mcp", body, "https://x")) == 10


def test_results_never_contain_third_party_content(tmp_path):
    c, _ = client({("GET", "https://jobsboard.dev/robots.txt"): ALLOW,
                   ("GET", "https://jobsboard.dev/v1/ai.md"): httpx.Response(200, text=MD),
                   ("GET", "https://www.example.com/robots.txt"): ALLOW,
                   ("GET", "https://www.example.com/jobs?q=senior+backend+engineer"):
                       httpx.Response(200, text=HTML)})
    targets = [{"id": "jb", "kind": "markdown", "url": "https://jobsboard.dev/v1/ai.md"},
               {"id": "board", "kind": "html", "url": "https://www.example.com/jobs?q={q}"}]
    results = rb.run(targets, [Q], c, WordEncoder(), sleep=lambda s: None)
    rb.write(results, tmp_path, datetime(2027, 1, 3, tzinfo=UTC))
    for f in tmp_path.iterdir():
        text = f.read_text()
        assert SECRET not in text and "<a href" not in text and "jobs.lever.co/acme" not in text


def test_requests_to_the_same_host_are_spaced():
    c, _ = client({("GET", "https://jobsboard.dev/robots.txt"): ALLOW,
                   ("GET", "https://jobsboard.dev/v1/ai.md"): httpx.Response(200, text=MD)})
    waits = []
    t = {"id": "jb", "kind": "markdown", "url": "https://jobsboard.dev/v1/ai.md"}
    rb.run([t], [Q, {"id": "q02", "q": "data engineer"}, {"id": "q03", "q": "ios"}], c, WordEncoder(),
           sleep=waits.append)
    assert len(waits) == 2 and all(4.0 < w <= rb.SPACING_SECONDS for w in waits)


def test_cookies_are_not_carried_between_requests():
    seen = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(200, text=MD, headers={"set-cookie": "session=abc; Path=/"})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    t = {"id": "jb", "kind": "markdown", "url": "https://jobsboard.dev/v1/ai.md"}
    rb.run([t], [Q, Q], c, WordEncoder(), sleep=lambda s: None)
    assert seen == [None, None, None]


def test_summary_and_chart_only_draw_measured_targets(tmp_path):
    c, _ = client({("GET", "https://jobsboard.dev/robots.txt"): ALLOW,
                   ("GET", "https://jobsboard.dev/v1/ai.md"): httpx.Response(200, text=MD),
                   ("GET", "https://www.example.com/robots.txt"): DENY})
    targets = [{"id": "jb", "kind": "markdown", "url": "https://jobsboard.dev/v1/ai.md"},
               {"id": "denied", "kind": "html", "url": "https://www.example.com/jobs?q={q}"}]
    rb.write(rb.run(targets, [Q], c, WordEncoder(), sleep=lambda s: None), tmp_path, datetime(2027, 1, 3, tzinfo=UTC))
    doc = json.loads((tmp_path / "latest.json").read_text())
    rows = {r["target"]: r for r in doc["summary"]}
    assert rows["jb"]["tokens_per_job"] == round(len(MD.split()) / 10, 1)
    assert rows["denied"]["statuses"] == {"robots_disallowed": 1} and rows["denied"]["tokens_per_job"] is None
    svg = rc.chart(doc)
    assert "not measured: robots_disallowed" in svg and svg.count("<path") == 1


def test_readiness_scan_keeps_only_score_fields():
    def handler(request):
        assert json.loads(request.content) == {"url": "https://jobsboard.dev"}
        return httpx.Response(200, json={"level": 3, "score": 72, "html": SECRET, "details": [SECRET]})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    (row,) = sr.run(c, ["jobsboard.dev"], sleep=lambda s: None)
    assert row == {"domain": "jobsboard.dev", "status": "ok", "level": 3, "score": 72}


def test_queries_and_targets_files_are_well_formed():
    qs = json.loads((ROOT / "benchmark" / "queries.json").read_text())["queries"]
    assert len(qs) == 10 and len({q["id"] for q in qs}) == 10
    ts = json.loads((ROOT / "benchmark" / "targets.json").read_text())["targets"]
    for t in ts:
        assert t["kind"] in ("html", "markdown", "mcp", "json")
        assert t["url"] is None or t["url"].startswith("https://")
    by_id = {t["id"]: t for t in ts}
    # the auth- and payment-walled comparisons are configured with their real endpoints
    assert by_id["jobo_mcp"] == {"id": "jobo_mcp", "kind": "mcp", "method": "POST",
                                 "url": "https://jobs-mcp.jobo.world/mcp"}
    assert by_id["stablejobs"] == {"id": "stablejobs", "kind": "json", "method": "POST",
                                   "url": "https://stablejobs.dev/api/coresignal/job-search"}


def test_jobo_and_stablejobs_walls_are_recorded_as_401_and_402_without_retrying():
    """As measured on 2026-12-21: no credentials, no payment, one request each, nothing parsed."""
    ts = {t["id"]: t for t in json.loads((ROOT / "benchmark" / "targets.json").read_text())["targets"]}
    c, calls = client({
        ("GET", "https://jobs-mcp.jobo.world/robots.txt"): ALLOW,
        ("POST", "https://jobs-mcp.jobo.world/mcp"): httpx.Response(401, json={"error": "unauthorized"}),
        ("GET", "https://stablejobs.dev/robots.txt"): httpx.Response(404, text="not found"),
        ("POST", "https://stablejobs.dev/api/coresignal/job-search"): httpx.Response(402, text=""),
    })
    jobo, stable = rb.run([ts["jobo_mcp"], ts["stablejobs"]], [Q], c, WordEncoder(), sleep=lambda s: None)
    assert (jobo.status, jobo.http_status, jobo.jobs_extracted) == ("http_401", 401, 0)
    assert (stable.status, stable.http_status, stable.jobs_extracted) == ("http_402", 402, 0)
    assert "authentication required" in jobo.note and "payment required" in stable.note
    assert calls.count("https://jobs-mcp.jobo.world/mcp") == 1
    assert calls.count("https://stablejobs.dev/api/coresignal/job-search") == 1
