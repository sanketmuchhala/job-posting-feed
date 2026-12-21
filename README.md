<div align="center">

# jobsboard.dev

**Live tech jobs straight from employers' own ATS boards: for humans, `curl`, and AI agents.**
Hourly. Free. Every Apply link goes to the employer, never an aggregator.

[![Live roles](https://jobsboard.dev/badges/live-roles.svg)](https://jobsboard.dev/)
[![90-day repost rate](https://jobsboard.dev/badges/repost-rate.svg)](https://jobsboard.dev/stats/)
[![Agent-native](https://jobsboard.dev/badges/agent-ready.svg)](https://jobsboard.dev/llms.txt)
[![Glama MCP score](https://glama.ai/mcp/connectors/dev.jobsboard/jobs/badges/score.svg)](https://glama.ai/mcp/connectors/dev.jobsboard/jobs)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Live board](https://jobsboard.dev/) · [Weekly stats](https://jobsboard.dev/stats/) ·
[Token-cost benchmark](benchmark/) · [Add a company (1-line PR)](#add-a-company-in-30-seconds)

</div>

800 company boards (Greenhouse, Lever, Ashby, Workday) are read through their public APIs every hour, filtered to
computer-science roles by a deterministic classifier, and published as a static site, JSON, Markdown, Atom feeds,
an MCP server and a weekly open-data snapshot. No sign-up, no tracking links, no paid APIs, no LLM in the pipeline.

## Try it in 5 seconds

**1. Terminal**

```sh
curl -sL jobsboard.dev/ai        # AI/ML roles as a table (plain text in a terminal, Markdown for agents)
curl -sL jobsboard.dev/fresh     # first seen in the last 24 hours, no reposts
curl -sL jobsboard.dev/remote    # remote roles
curl -sL jobsboard.dev/h1b       # roles that state visa sponsorship
```

> `-L` follows the http→https redirect. The short routes and `/mcp` are served by a Cloudflare Worker
> ([docs/cloudflare-setup.md](docs/cloudflare-setup.md)); until it is deployed, use the static files below,
> for example `curl -sL jobsboard.dev/v1/ai.md`.

**2. One-line MCP install** (remote, no auth, 6 read-only tools: `search_jobs`, `get_job`, `list_fresh_jobs`,
`get_company_ghost_stats`, `search`, `fetch`)

```sh
claude mcp add --transport http jobsboard https://jobsboard.dev/mcp            # Claude Code
gemini mcp add -s user --transport http jobsboard https://jobsboard.dev/mcp    # Gemini CLI
copilot mcp add --transport http jobsboard https://jobsboard.dev/mcp           # GitHub Copilot CLI
```

One click: [Install in VS Code](https://vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522jobsboard%2522%252C%2522type%2522%253A%2522http%2522%252C%2522url%2522%253A%2522https%253A%252F%252Fjobsboard.dev%252Fmcp%2522%257D) ·
[Add to Cursor](https://cursor.com/install-mcp?name=jobsboard&config=eyJ1cmwiOiJodHRwczovL2pvYnNib2FyZC5kZXYvbWNwIn0%3D) ·
[Connect in Claude](https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=jobsboard.dev&connectorUrl=https%3A%2F%2Fjobsboard.dev%2Fmcp)

**3. A local, private resume matcher**

```sh
npx skills add sanketmuchhala/jobboard
```

Installs [`local-resume-job-scout`](skills/local-resume-job-scout/SKILL.md): your agent reads your resume on your
machine, sends only generic filters to the MCP server, and returns a scored top 5 with honest gaps. It never
uploads the resume and never applies for you.

**4. Raw data**

| | |
|---|---|
| Markdown | [`/v1/ai.md`](https://jobsboard.dev/v1/ai.md) · [`/v1/fresh-24h.md`](https://jobsboard.dev/v1/fresh-24h.md) · [`/v1/remote.md`](https://jobsboard.dev/v1/remote.md) · [`/v1/h1b.md`](https://jobsboard.dev/v1/h1b.md) |
| JSON | [`/v1/jobs.json`](https://jobsboard.dev/v1/jobs.json) · [`/v1/jobs.jsonl`](https://jobsboard.dev/v1/jobs.jsonl) · [`/v1/schema.json`](https://jobsboard.dev/v1/schema.json) · [`/v1/companies.json`](https://jobsboard.dev/v1/companies.json) |
| Atom | [`/feeds/all.xml`](https://jobsboard.dev/feeds/all.xml) plus per-category and per-company feeds |
| Parquet / CSV (weekly, CC-BY-4.0) | [`jobs.parquet`](https://raw.githubusercontent.com/sanketmuchhala/jobboard/snapshots/latest/jobs.parquet) · [`jobs.csv.gz`](https://raw.githubusercontent.com/sanketmuchhala/jobboard/snapshots/latest/jobs.csv.gz) |

Query the Parquet file in the browser with [DuckDB-WASM](https://shell.duckdb.org/), no download:

```sql
SELECT category, count(*) AS n, median(comp_min_usd) AS median_min_usd
FROM 'https://raw.githubusercontent.com/sanketmuchhala/jobboard/snapshots/latest/jobs.parquet'
GROUP BY 1 ORDER BY n DESC;
```

## Weekly receipts

<a href="https://jobsboard.dev/stats/"><img src="https://jobsboard.dev/stats/charts/longevity-breakdown.svg" alt="How long open roles have been visible, by category" width="720"></a>

Every Sunday: longevity by category, median time to close, AI coding tools named in job descriptions, pay and
visa transparency by ATS, and net hiring velocity on a constant employer panel, at [jobsboard.dev/stats](https://jobsboard.dev/stats/).
Everything is observed from public ATS snapshots; a long-open role is often evergreen or multi-headcount hiring, and
nothing here is a judgment about any employer.

## Token-cost benchmark

How many tokens does an agent spend to get 10 usable jobs? [`benchmark/`](benchmark/) measures it logged out,
honouring robots.txt, keeping only aggregate numbers. On jobsboard.dev's own Markdown feed: 19.6 KB, ~6,500
`o200k_base` tokens for 100 roles with direct links (measured 2026-12-20). The comparative run against other
sources is documented in [benchmark/README.md](benchmark/README.md).

The MCP server is listed on Glama: [glama.ai/mcp/connectors/dev.jobsboard/jobs](https://glama.ai/mcp/connectors/dev.jobsboard/jobs)
(score, tool definitions and a live inspector).

## Add a company in 30 seconds

1. Find the company's job board: `boards.greenhouse.io/<token>`, `jobs.lever.co/<token>`, `jobs.ashbyhq.com/<token>`.
2. Add one line to [`data/companies.csv`](data/companies.csv):
   `acme,Acme,greenhouse,acme,B,other,https://boards.greenhouse.io/acme,`
3. Open a pull request. The [roster check](.github/workflows/pr-company-check.yml) validates the row and probes
   that board's public API once, then comments with the result.

Check locally with `uv run python scripts/validate_companies.py data/companies.csv`.

## How it works

A computer-science job board where every Apply link goes straight to the employer. Jobs come from
companies' own public job boards: the documented APIs of Greenhouse, Lever and Ashby, and the
JSON endpoint behind Workday career sites (not a documented API; owner-approved, see
[ATTRIBUTION.md](ATTRIBUTION.md)). There are no aggregators, redirects, tracking links or sign-in
walls in between. Each job is classified into a CS role taxonomy and enriched with seniority,
location, work mode, salary and visa signals, and you can filter by any of them.

- **Validation gate.** Every `apply_url` must be on the employer's own domain, or on the
  canonical ATS page for that same company (for example `jobs.lever.co/{company}/...`, or
  `{company}.wd5.myworkdayjobs.com/...` on that company's own Workday tenant).
  Aggregators, redirectors, shorteners, lookalike hosts (`boards.greenhouse.io.example.com`),
  URLs carrying a redirect target (`?url=https://...`), non-https links and another company's
  ATS page are quarantined and never published. The API checks every row again before serving it.
  See `ingest/url_validator.py`.
- **Polite and anonymous.** No auth, cookies, proxies or browsers. robots.txt is checked for
  every URL, requests are limited to 2 per second per host with jitter, 429 responses get
  exponential backoff, and connect/read timeouts are explicit.
- **Nothing is dropped silently.** A job whose classification or enrichment fails is kept
  (`classification_status = 'pending'` or `enrich_version` NULL) and retried by the backfill.
- Sources, terms and the reasons some sources are disabled are in [ATTRIBUTION.md](ATTRIBUTION.md).

## Layout

| Path | What |
|---|---|
| `ingest/` | one worker per ATS, `normalize.py`, the `url_validator.py` gate, `dedupe.py`, `run.py` (ingest), `export.py` (static feed), `backfill.py`, `evaluate.py`, `verify_companies.py` |
| `ingest/taxonomy.py`, `config/taxonomy.yml` | CS taxonomy v1.0: 10 categories, 197 specialties, aliases, patterns, non-CS phrases |
| `ingest/classify.py` | deterministic title classifier (no network, no AI service) |
| `ingest/enrich/` | `seniority.py`, `location.py`, `work_mode.py`, `salary.py`, `visa.py` |
| `db/` | `store.py` (SQLite or Postgres), `migrations/` (additive, per-dialect files allowed), `classification.py`, `enrichment.py`, `migrate.py` |
| `review.py` | review CLI for low-confidence classifications and manual overrides |
| `api/` | read-only WSGI API: `params.py` (validation), `query.py` (search, facets), `app.py`, `server.py` |
| `web/` | the board: `index.html`, `assets/js/` (ES modules, no build step), `config.js` (`API_BASE`), `tests/` (jsdom) |
| `refresh/expiry.py` | nightly check: re-GET each `apply_url`; 404 or 410 marks the job expired |
| `data/companies.csv` | the roster: 800 verified boards (383 Ashby, 330 Greenhouse, 71 Lever, 12 Workday; 160 tier A fetched hourly); `config/companies.yml` is the older format, still read when the CSV is absent |
| `config/company_candidates.yml`, `reports/company_verification.{json,md}` | candidate list and the last live verification report |
| `.github/workflows/collect-jobs.yml` | "Hourly ingest": GitHub scraper at :17 every hour (tier A + one tier-B shard), runs `ingest/cycle.py` |
| `ingest/cycle.py`, `ingest/github_store.py` | one collection cycle against the GitHub store (release databases, history commits, Pages trigger) |
| `ingest/railway_loop.py`, `Dockerfile.api` | Railway: the same cycle at 00/06/12/18 UTC, next to the live API |
| `db/archive.py`, `db/pack.py` | move jobs closed over 30 days ago to the archive database; pack/unpack databases for the release |
| `data/history/` | one row per collection run, committed by the scrapers |
| `.github/workflows/jobboard.yml` | the only Pages publisher: newest stored data -> export -> deploy (after each stored run and on `web/**` changes) |
| `.github/workflows/ci.yml` | every push and PR: ruff, pytest, frontend tests |

## Setup and run

Requires [uv](https://docs.astral.sh/uv/) (Python 3.12 is installed by uv). Node 20+ is needed only for the frontend tests.

```sh
make setup            # uv sync
make migrate          # apply schema migrations (python -m db.migrate; --check lists pending ones)
make ingest           # fetch every board in data/companies.csv (classifies and enriches as it stores)
make backfill         # classify/enrich rows that are pending or stale (idempotent, resumable)
make refresh          # expiry check (re-GET apply URLs)
make export           # write public/ (the board plus data/jobs.json and data/jobs.csv)
make serve            # export, then serve public/ at http://127.0.0.1:8787
make api              # serve /api/jobs at http://127.0.0.1:8000 (development server)
```

The default database is SQLite at `data/jobs.db`. Point any command at Postgres with
`DATABASE_URL=postgresql://user:pass@host:5432/jobs`. `make up` starts Postgres 16, the
collector service and the API with docker-compose.

## Classification

`uv run python -c "from ingest.classify import classify; print(classify('Senior Staff ML Engineer, Ranking'))"`

- Titles are normalized: Unicode folded to ASCII, abbreviations expanded (SWE, SDE, SDET, MLE, SRE,
  TPM, DBA, BI, NLP, CV, IAM, SOC, GRC, AppSec, DevSecOps, GenAI, LLM, MLOps, CTO, CISO…). They are
  then split into segments on `, ; : | ( ) [ ] - /` and dashes; the head segment carries the most weight.
- Aliases, weak aliases and patterns are matched at word boundaries. A match contained in a
  longer one is dropped, and qualifiers refine the specialty ("Backend Engineer, Payments").
- `non_cs` is used only when a non-CS phrase (sales, recruiting, legal, mechanical without
  computing…) is in the head segment and no CS role is.
- Confidence is a documented heuristic (`ingest/classify.py`). Results under **0.75** become
  `uncategorized` with the best candidate kept, so they can be reviewed.
- Each result records category, subcategory, confidence, status, matched keywords, seniority,
  taxonomy version, related categories and the reasons.

Seniority (`ingest/enrich/seniority.py`) has separate IC and management tracks: intern, entry,
mid, senior, staff, principal, lead, manager, director, executive, unknown. Numeric levels are
read conservatively ("II" is mid, "III" and above are unknown).

### Benchmark: please read

The originally planned 50-title fixture was not available. `tests/fixtures/benchmark_proposed.yml`
holds 50 real titles pulled from the live ATS APIs, with provenance. They were labelled by the
assistant and committed **before** the classifier existed; the owner approved them **temporarily**
on 2026-12-20 (`owner-approved-temporary`). The taxonomy was then built
with those titles in view, so the 50/50 score is a regression gate, **not** an accuracy claim.

Blind holdout: `holdout2_titles.yml` has 60 random live titles, labelled blind before
evaluation. The classifier scored **45/60 on category (75%), 44/60 exact, and 0 non-CS false
positives**; all 23 titles it classified got the right category, and the other 15 abstained as
uncategorized. Abstentions count as wrong. Run it yourself:

```sh
uv run python -m ingest.evaluate tests/fixtures/benchmark_proposed.yml
uv run python -m ingest.evaluate tests/fixtures/holdout2_titles.yml --json
```

## Review CLI

```sh
uv run python review.py queue --max-confidence 0.75 --company stripe   # what needs a human
uv run python review.py show <job_id>
uv run python review.py override <job_id> backend-engineer --note "payments backend"
uv run python review.py non-cs <job_id> --note "sales role"
uv run python review.py clear <job_id>
uv run python review.py reclassify-all --batch 500 --resume-after <job_id>
uv run python review.py stats
```

Overrides live in `classification_overrides`. Ingest, reclassify and backfill never overwrite
them: an override always wins, with confidence 1.0 and source `override`.

## Enrichment

| Field | Rules |
|---|---|
| location | ISO-2 country, US state and Canadian province codes, multiple locations (`job_locations`), remote scope (US, EMEA, global…). No geocoder. |
| work_mode | structured ATS field first, then location, title and description, with negations ("not remote") handled |
| salary | structured ranges first (Greenhouse pay ranges, Lever salaryRange, Ashby compensation), then description text. Bonus, equity, benefits, "up to" and stipends are rejected. Currency and period are kept as stated and **never converted**. |
| visa | sentence-level: yes, no, conditional or unknown, with the evidence sentence kept. A role-specific "no" beats a general "yes"; other conflicts give unknown. F-1/OPT mentions alone are not "yes". |

On the live data (15,156 jobs) 70% have a salary, 45% a known work mode, 86% a country and
7% a visa signal. Everything else stays `unknown`; nothing is guessed.

## Migrations and backfill

Migrations are additive and recorded in `schema_migrations`: 0001 init, 0002 classification,
0003 enrichment, 0004 full-text search (FTS5 on SQLite, a weighted `tsvector` plus GIN index on
Postgres), and 0005 API covering index. The API never migrates; run `make migrate` with an
admin credential.

```sh
uv run python -m ingest.backfill --dry-run             # what would change
uv run python -m ingest.backfill --batch 500           # keyset-batched, resumable, idempotent
uv run python -m ingest.backfill --resume-after j_abc  # continue after a given id
uv run python -m ingest.backfill --only enrich --rebuild-fts
```

Checked on a copy of the live database: 15,157 rows before and after, an identical hash of
`(id, apply_url)`, and a second run processed 0 rows.

## API

`GET /api/jobs` (also served at `/jobboard/api/jobs`), `GET /api/taxonomy`, `GET /api/health`.
Read-only JSON with `nosniff`, `Cache-Control: public, max-age=60` and CORS for GET.

| Parameter | Values |
|---|---|
| `q` | full-text search over title, company and description (≤ 200 chars; search syntax is neutralized) |
| `category`, `subcategory`, `seniority`, `work_mode`, `country`, `city`, `remote_scope`, `company`, `ats`, `visa` | multi-select: repeat the key or use commas. OR within a group, AND across groups. `city` is case-insensitive. |
| `status` | `classified` (default: CS roles), `uncategorized`, `non_cs`, `pending`, `all` |
| `posted_within` | `7` or `7d` (days), `24h` (hours); 1 hour to 365 days |
| `salary_min`, `salary_currency`, `salary_period`, `has_salary` | salary filters need one currency and one period |
| `sort` | `relevance` (default with `q`), `newest` (default), `oldest`, `company`, `salary_desc`, `salary_asc` |
| `page`, `page_size` | page_size ≤ 100 |

The brief's spellings are accepted as aliases: `remote=true|false`, `visa_sponsorship`, `currency`,
`seniority=new-grad`, `salary_period=annual`. The board accepts them in shared links too.

The response is `{results, meta: {total, page, pages, sort, withheld…}, facets}`. Facets are
disjunctive: each group is counted with every filter applied except its own, and selected values
are always returned, with count 0 if nothing matches. Unknown or invalid parameters return 400
with every problem listed.

```sh
curl 'http://127.0.0.1:8000/api/jobs?category=ai&remote=true&posted_within=7d'
curl 'http://127.0.0.1:8000/api/jobs?category=cybersecurity&posted_within=24h'
curl 'http://127.0.0.1:8000/api/jobs?category=data&subcategory=data-scientist&seniority=new-grad'
curl 'http://127.0.0.1:8000/api/jobs?category=software-engineering&country=US&visa_sponsorship=yes'
curl 'http://127.0.0.1:8000/api/jobs?q=python&work_mode=hybrid&city=New%20York'
curl 'http://127.0.0.1:8000/api/jobs?salary_min=120000&currency=USD&salary_period=annual'
```

On the 15,156-row SQLite database these took 2–160 ms each, facets included; the first request
after start also checks the schema (about 0.6 s).

**Production** is set up like rtx-tracker ([docs/api-first.md](docs/api-first.md)): two scrapers, on
GitHub Actions (hourly) and on Railway (every 6 hours, all boards), run the same collection cycle and push to this
repository. The data lives in its `data` release as two packed SQLite files, the main database (open jobs
and anything closed in the last 30 days, ~12 MB) and the archive (everything older); each run commits a
history row to `data/history/`. The live API runs on Railway at
https://api-production-4b2d10a7.up.railway.app; the site falls back to the snapshot without it. Costs and
the rules that keep them near $0: [docs/costs.md](docs/costs.md).

Get the current data locally:

```bash
gh release download data -p 'main-*' -D stored   # newest copies are last by name
uv run python -m db.pack unpack "$(ls stored/main-*.db.xz | tail -1)" data/jobs.db
```

## Frontend

The page has sidebar filters on desktop and a filter drawer on mobile. Facets show counts; the
company list has a search box, and the specialty list follows the chosen category. Filters show
as chips, with "Clear all", sorting and a slider pager. The URL holds all the state: filter clicks
add history entries, search replaces them, and Back/Forward work. Links shared before the CS
filters (`?type=internship`, `?work=remote`…) are translated. All DOM is built with
`textContent`, and only https apply links are rendered.

While `API_BASE` is empty, the board uses the **client-side fallback**
(`web/assets/js/static-source.js`). It downloads `data/jobs.json` once and applies the same
filter and facet rules in the browser, and the page says so. On the live export, its totals and
all facet counts matched the server API exactly for filter-only queries. Its text search covers
title, company and location only, because the export has no descriptions.

`data/jobs.json` keeps schema `jobboard/direct-v1`. The original 11 columns keep their names and
positions; the CS columns are appended after them, along with a `taxonomy` lookup. CSV columns
are likewise only appended.

## Data model

`jobs` holds one row per real-world job (after dedupe), with `apply_url NOT NULL` and
`CHECK (apply_url LIKE 'https://%')`, plus the classification and enrichment columns. Status is one of:

- `active`
- `closed`: gone from the employer's board
- `expired`: the apply URL returned 404 or 410

Only `active` jobs are served. `job_postings` maps every ATS record to its job; `job_locations`
holds one row per location; `quarantine` keeps rejected records and the reason;
`classification_overrides` holds human decisions; `ingest_log` records every board on every run.

Dedupe is exact on `(ats, external_id)`. Across ATSs it fuzzy-matches normalized title, company
and location, and keeps the employer-domain link when both exist. `posted_at` keeps the earliest
known posting time.

Closing is guarded. A board that fails, or answers with no jobs (or under 20% of 20+ active
jobs), closes nothing that run; the drop is acted on only after 3 consecutive runs look the same.

## Tests

```sh
make test            # Python, offline: HTTP goes through httpx.MockTransport and sockets are blocked
npm ci && npm test   # frontend: node:test + jsdom (no headless browser)
TEST_POSTGRES_URL=postgresql://user@localhost:5432/scratch uv run pytest tests/test_postgres.py tests/test_api.py
```

The suites cover:

- the URL gate fixtures at both ingest and the API;
- dedupe and enrichment idempotency, and overrides surviving re-ingest;
- expiry and close safety, and preserved posting dates;
- the classifier benchmark gate, the enrichment rules, and API validation and facets;
- XSS and `javascript:` links in the UI, history handling, and out-of-order responses.

## Adding a company or a source

- **Workday company:** the slug is the tenant and `board` is `{wdN}/{site}` from its career-site URL,
  e.g. `nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite` gives
  `{slug: nvidia, board: wd5/NVIDIAExternalCareerSite, name: NVIDIA}`.
- **Company:** add a candidate to `config/company_candidates.yml` and run
  `uv run python -m ingest.verify_companies --only candidates`. This makes live, polite API calls
  and checks the endpoint, the jobs, parsing, direct URLs, at least one CS job, and board identity.
  `--apply-additions` appends verified boards to `config/companies.yml`; it never removes any.
- **Source:** needs the owner's approval first, then a terms review in ATTRIBUTION.md, a worker in
  `ingest/` and an entry in `ingest/sources.py`.
