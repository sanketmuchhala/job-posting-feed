"""Agent token-cost benchmark: what it costs an agent, in bytes and tokens, to get 10 usable jobs from each source.

    uv run --with tiktoken python benchmark/run_benchmark.py [--targets jobsboard_markdown,jobsboard_mcp]
                                                             [--queries q01,q02] [--out benchmark/results]

Rules this harness enforces in code (see README.md):
- logged out: no cookies are kept, no auth headers, no tokens; a 401/402/403 is recorded as the result.
- robots.txt is fetched first for every host; a disallowed URL is recorded as `robots_disallowed` and never fetched.
- no CAPTCHA, bot-check or rate-limit circumvention; a challenge page is recorded as the failure mode.
- 5 seconds between requests to any host; one request per query and target.
- response bodies live only in memory for the measurement and are discarded; only aggregate numbers are written.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

HERE = Path(__file__).resolve().parent
UA = "JobsBoardDevBenchmark/1.0 (+https://github.com/sanketmuchhala/jobboard/tree/main/benchmark)"
SPACING_SECONDS = 5.0
MAX_HOPS = 10
WANT = 10
TOKENIZER = "o200k_base"
ATS_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "smartrecruiters.com",
             "recruitee.com", "pinpointhq.com", "workable.com", "bamboohr.com", "icims.com", "jobvite.com")
CHALLENGE = re.compile(r"captcha|challenge-platform|cf-chl|are you a robot|unusual traffic|px-captcha", re.I)

# Extraction: count distinct job entries an agent could use, by format. Deliberately simple and documented.
MD_ROW = re.compile(r"^\|(?!\s*:?-)(?!\s*Company\s*\|).+\|\s*(https?://\S+?)\s*\|\s*$", re.M)
HTML_JOB_LINK = re.compile(r"""href=["']([^"']*(?:/jobs/view/|/viewjob\?|/job/|/jobs/|jk=)[^"']*)["']""", re.I)


@dataclass
class Result:
    target: str
    query_id: str
    status: str            # ok | http_<code> | robots_disallowed | not_configured | challenge | error
    http_status: int | None
    payload_bytes: int
    tokens: int | None
    redirect_hops: int
    final_host: str | None
    latency_ms: int | None
    jobs_extracted: int
    extraction_success: float   # min(jobs, 10) / 10
    ats_link_share: float | None  # share of extracted links on an employer ATS domain
    note: str = ""


def count_tokens(text: str, encoder) -> int | None:
    return len(encoder.encode(text, disallowed_special=())) if encoder is not None else None


def load_encoder():
    try:
        import tiktoken
    except ImportError:
        print("note: tiktoken not installed; token counts will be null (run with `uv run --with tiktoken`)",
              file=sys.stderr)
        return None
    return tiktoken.get_encoding(TOKENIZER)


def on_ats(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in ATS_HOSTS)


def extract(kind: str, body: str, base: str) -> list[str]:
    """Job links an agent could act on, deduplicated, in page order."""
    links: list[str] = []
    if kind == "markdown":
        links = MD_ROW.findall(body)
    elif kind in ("mcp", "json"):
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if isinstance(data, dict) and "result" in data:  # MCP tools/call
            data = data["result"].get("structuredContent") or data["result"]
        found: list[str] = []

        def walk(o) -> None:
            if isinstance(o, dict):
                for k, v in o.items():
                    if k in ("apply_url", "url", "absolute_url", "jobUrl") and isinstance(v, str):
                        found.append(v)
                    else:
                        walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(data)
        links = found
    else:
        links = [urljoin(base, h) for h in HTML_JOB_LINK.findall(body)]
    seen, out = set(), []
    for u in links:
        if u not in seen and u.startswith("http"):
            seen.add(u)
            out.append(u)
    return out


class Robots:
    def __init__(self, client: httpx.Client):
        self.client, self.cache = client, {}

    def allowed(self, url: str) -> tuple[bool, str]:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self.cache:
            rp = RobotFileParser()
            try:
                r = self.client.get(root + "/robots.txt")
                if r.status_code in (401, 403):
                    rp.disallow_all = True
                elif r.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(r.text.splitlines())
            except httpx.HTTPError:
                rp.disallow_all = True  # cannot read the rules: do not fetch
            self.cache[root] = rp
        rp = self.cache[root]
        return rp.can_fetch(UA, url), root + "/robots.txt"


def mcp_body(q: str) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search_jobs", "arguments": {"q": q, "limit": WANT}}}


def fetch(client: httpx.Client, method: str, url: str, payload: dict | None) -> tuple[httpx.Response, int, int]:
    """Follow redirects by hand to count hops. Returns (final response, hops, latency ms)."""
    hops, started = 0, time.monotonic()
    client.cookies.clear()  # logged out: nothing from an earlier request is sent
    headers = ({"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"} if payload
               else {"Accept": "text/markdown, text/html, */*"})
    r = client.request(method, url, json=payload, headers=headers)
    while r.is_redirect and hops < MAX_HOPS:
        hops += 1
        url = urljoin(str(r.url), r.headers["location"])
        r = client.get(url)
    return r, hops, int((time.monotonic() - started) * 1000)


def measure(target: dict, query: dict, client: httpx.Client, robots: Robots, encoder) -> Result:
    base = Result(target["id"], query["id"], "not_configured", None, 0, None, 0, None, None, 0, 0.0, None)
    if not target.get("url"):
        base.note = "no documented URL configured in targets.json"
        return base
    url = target["url"].replace("{q}", quote_plus(query["q"]))
    ok, robots_url = robots.allowed(url)
    if not ok:
        base.status, base.note = "robots_disallowed", f"disallowed by {robots_url}; not fetched"
        return base
    payload = mcp_body(query["q"]) if target["kind"] == "mcp" else None
    try:
        r, hops, ms = fetch(client, target.get("method", "GET"), url, payload)
    except httpx.HTTPError as exc:
        base.status, base.note = "error", type(exc).__name__
        return base
    body = r.text  # in memory only; discarded when this function returns
    links = extract(target["kind"], body, str(r.url)) if r.status_code == 200 else []
    status = "ok" if r.status_code == 200 else f"http_{r.status_code}"
    if r.status_code in (200, 403, 429) and CHALLENGE.search(body[:20000]) and len(links) == 0:
        status = "challenge"
    result = Result(
        target=target["id"], query_id=query["id"], status=status, http_status=r.status_code,
        payload_bytes=len(r.content), tokens=count_tokens(body, encoder), redirect_hops=hops,
        final_host=urlsplit(str(r.url)).hostname, latency_ms=ms, jobs_extracted=len(links),
        extraction_success=round(min(len(links), WANT) / WANT, 2),
        ats_link_share=round(sum(on_ats(u) for u in links) / len(links), 2) if links else None,
        note={401: "authentication required (recorded, not attempted)",
              402: "payment required (recorded, not attempted)"}.get(r.status_code, ""))
    del body, r
    return result


def summarize(results: list[Result]) -> list[dict]:
    rows = []
    for t in sorted({r.target for r in results}):
        mine = [r for r in results if r.target == t]
        fetched = [r for r in mine if r.http_status is not None]
        med = (lambda xs: round(statistics.median(xs), 1) if xs else None)  # noqa: E731
        rows.append({
            "target": t, "runs": len(mine), "statuses": dict(sorted({r.status: sum(x.status == r.status for x in mine)
                                                                     for r in mine}.items())),
            "median_kb": med([r.payload_bytes / 1024 for r in fetched]),
            "median_tokens": med([r.tokens for r in fetched if r.tokens is not None]),
            "median_latency_ms": med([r.latency_ms for r in fetched if r.latency_ms is not None]),
            "mean_extraction_success": round(statistics.mean([r.extraction_success for r in mine]), 2) if mine else 0,
            "median_redirect_hops": med([r.redirect_hops for r in fetched]),
            "tokens_per_job": med([r.tokens / min(r.jobs_extracted, WANT) for r in fetched
                                   if r.tokens and r.jobs_extracted]),
        })
    return rows


def run(targets: list[dict], queries: list[dict], client: httpx.Client, encoder,
        sleep: Callable[[float], None] = time.sleep, spacing: float = SPACING_SECONDS) -> list[Result]:
    robots, last, results = Robots(client), {}, []
    for q in queries:
        for t in targets:
            host = urlsplit(t["url"]).hostname if t.get("url") else None
            if host and host in last:
                wait = spacing - (time.monotonic() - last[host])
                if wait > 0:
                    sleep(wait)
            results.append(measure(t, q, client, robots, encoder))
            if host:
                last[host] = time.monotonic()
    return results


def write(results: list[Result], out: Path, now: datetime) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%MZ")
    path = out / f"benchmark-{stamp}.json"
    doc = {"generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "tokenizer": TOKENIZER, "user_agent": UA,
           "spacing_seconds": SPACING_SECONDS, "want_jobs": WANT, "summary": summarize(results),
           "runs": [asdict(r) for r in results]}
    path.write_text(json.dumps(doc, indent=2) + "\n")
    with open(out / f"benchmark-{stamp}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(results[0])) if results else ["target"])
        w.writeheader()
        for r in results:
            w.writerow(asdict(r))
    (out / "latest.json").write_text(json.dumps(doc, indent=2) + "\n")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--targets", help="comma-separated target ids (default: all in targets.json)")
    ap.add_argument("--queries", help="comma-separated query ids (default: all 10)")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args(argv)
    targets = json.loads((HERE / "targets.json").read_text())["targets"]
    queries = json.loads((HERE / "queries.json").read_text())["queries"]
    if a.targets:
        want = set(a.targets.split(","))
        targets = [t for t in targets if t["id"] in want]
    if a.queries:
        want = set(a.queries.split(","))
        queries = [q for q in queries if q["id"] in want]
    with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(20.0, connect=10.0),
                      follow_redirects=False, cookies=None) as client:
        client.cookies.clear()
        results = run(targets, queries, client, load_encoder())
    path = write(results, a.out, datetime.now(UTC))
    print(json.dumps(summarize(results), indent=2))
    print(f"wrote {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
