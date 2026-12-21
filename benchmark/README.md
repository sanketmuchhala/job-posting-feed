# Agent token-cost benchmark

How many bytes and tokens does an AI agent spend to get **10 usable job postings** (title, company, a working apply
link) from a job source, logged out? This folder measures that, reproducibly, and keeps only aggregate numbers.
It is self-contained (its own `queries.json`, `targets.json`, scripts and results) so it can be split into a
standalone repository later.

## What is measured

For each of the 10 queries in `queries.json` and each target in `targets.json`, one request:

| Field | Meaning |
|---|---|
| `payload_bytes` | Response body size after HTTP decompression. |
| `tokens` | `len(tiktoken.get_encoding("o200k_base").encode(body))`. Null when tiktoken is not installed. |
| `redirect_hops` | Redirects followed (by hand, max 10) before the final response; `final_host` is where it ended. |
| `http_status`, `status` | `ok`, `http_<code>`, `robots_disallowed`, `challenge` (a bot check was served), `not_configured`, `error`. |
| `latency_ms` | Wall time of the request including redirects. |
| `jobs_extracted` | Distinct job links a simple, documented extractor finds (Markdown table rows ending in a URL; `apply_url`/`url` fields in JSON or MCP results; `/jobs/view/`, `/viewjob?`, `/job/`, `/jobs/` links in HTML). |
| `extraction_success` | `min(jobs_extracted, 10) / 10`. |
| `ats_link_share` | Share of extracted links that point at an employer ATS domain (Greenhouse, Lever, Ashby, Workday, …). |

`summary` in the results gives per-target medians and **tokens per usable job** = tokens ÷ min(jobs, 10).
A source that returns 100 jobs in one payload still pays for the whole payload; that is the agent's real cost.

## Rules (enforced in `run_benchmark.py`, covered by `tests/test_benchmark.py`)

- **Logged out.** No accounts, cookies are cleared before every request, no auth headers. A 401 or 402 is the
  result (recorded with a note), never something to work around.
- **robots.txt first.** Each host's robots.txt is read before anything else; a URL it disallows for our user agent
  (`JobsBoardDevBenchmark/1.0 (+repo URL)`) is recorded as `robots_disallowed` and **not fetched**. If robots.txt
  cannot be read, the host is not fetched.
- **No bypassing.** No headless browser, no CAPTCHA solving, no proxies, no rotating user agents, no retries on
  429. A bot-check page is recorded as `challenge`.
- **Spacing.** At least 5 seconds between two requests to the same host; one request per query and target.
- **Nothing third-party is kept.** Bodies exist only in memory during the measurement and are dropped; result
  files hold numbers, status codes and host names only. Nothing is redistributed.
- **No guessed endpoints.** A target without a documented URL stays `url: null` (`not_configured`) until someone
  fills in a real one.

## Targets

| id | URL | Notes |
|---|---|---|
| `linkedin_public_search` | linkedin.com/jobs/search | Logged-out public page; runs only if robots.txt allows it. |
| `indeed_public_search` | indeed.com/jobs | Same. |
| `workday_html_shell` | an employer's myworkdayjobs.com site | The HTML shell an agent gets without the JSON API. |
| `meetfrank_markdown` | meetfrank.com/ai/jobs/markdown | Markdown feed (URL from the project brief; unverified). |
| `jobo_mcp` | jobs-mcp.jobo.world/mcp | Remote MCP: `tools/list` is public, but `tools/call search_jobs` answers `http_401` logged out (measured 2026-12-21, q01: 71 bytes, 0 jobs). Recorded, not attempted. |
| `stablejobs` | stablejobs.dev/api/coresignal/job-search | Pay-per-call API (POST; GET answers 405): `http_402` without payment (measured 2026-12-21, q01: 0 bytes, 0 jobs). Recorded, not paid. |
| `jobsboard_mcp` | jobsboard.dev/mcp | `tools/call search_jobs` with the query, limit 10. |
| `jobsboard_markdown` | jobsboard.dev/v1/ai.md | Static hourly Markdown feed; the query is not used. |

## Reproduce

```bash
uv run --with tiktoken python benchmark/run_benchmark.py                 # all targets, 10 queries (~2 min)
uv run --with tiktoken python benchmark/run_benchmark.py --targets jobsboard_markdown,jobsboard_mcp --queries q01,q02
uv run python benchmark/render_chart.py                                    # results/token-cost.svg (+ .png)
uv run python benchmark/scan_readiness.py                                  # results/readiness.json
```

Tokenizer: tiktoken `o200k_base` (the encoding the tiktoken version you install ships; the version is whatever
`uv run --with tiktoken` resolves, recorded nowhere else, so pin it with `--with tiktoken==<v>` for an exact rerun).
`scan_readiness.py` sends only the public domain name to `https://isitagentready.com/api/scan` and keeps only
level/score fields.

## Results

`results/` is written by the scripts. Published numbers should always say when they were taken, which targets
were measured, and which were not (and why); the chart lists unmeasured targets with their status instead of
drawing a bar.
