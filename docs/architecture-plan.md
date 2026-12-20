# Architecture plan: the blueprint mapped onto this repository

Source: `Agent-Native Job Board Blueprint.md` (the owner's research document) and the master execution
prompt of 2026-12-20. This file records where each blueprint piece lands in the code that already runs
jobsboard.dev, and where this repo deliberately differs from the blueprint and why. The rule applied
throughout: **keep what works, contracts and URLs included, and add to it.** Nothing is rebuilt in
parallel.

## What already exists (audit, 2026-12-20, commit 84087d8)

| Area | Where | State |
|---|---|---|
| ATS workers | `ingest/greenhouse.py`, `lever.py`, `ashby.py`, `workday.py` (sync `PoliteClient`, robots.txt honoured, ≤2 req/s per host, 429 backoff) | live, 77 boards |
| SmartRecruiters worker | `ingest/smartrecruiters.py` | written, **disabled**: its robots.txt disallows every agent but LinkedInBot |
| Roster | `config/companies.yml` (+ `company_candidates.yml`, `reports/company_verification.*`) | 77 live-verified boards |
| URL gate | `ingest/url_validator.py` (`is_direct`): only employer / ATS URLs, no aggregators, shorteners or redirects | at ingest and at the API |
| Normalize, dedupe | `ingest/normalize.py`, `ingest/dedupe.py` (cross-ATS merge) | live |
| Classifiers (no LLM) | `ingest/classify.py` + `config/taxonomy.yml` (10 categories), `ingest/enrich/` (seniority, location, work mode, salary, visa) | live, benchmark 50 titles |
| Ledger | SQLite: `jobs`, `job_postings`, `ingest_log`, `quarantine`, `classification_overrides`, `job_locations`, FTS5 (`db/migrations/`) | live |
| Storage | GitHub release `data`: `main-*.db.xz` (open jobs + closed within 30 days) and `archive-*.db.xz` (`db/pack.py`, `db/archive.py`) | live |
| Scrapers | `ingest/cycle.py`, run by GitHub Actions (`collect-jobs.yml`) and Railway (`ingest/railway_loop.py`) | live |
| Run history | `data/history/YYYY-MM-DD.csv`, committed by each run | live |
| API | `api/` (WSGI, FTS search, facets), on Railway | live |
| Site | `web/` (vanilla ES modules, no build step), exported by `ingest/export.py` to `public/`, deployed by `jobboard.yml` to GitHub Pages behind Cloudflare | live |
| Contracts to keep | `/data/jobs.json` (schema `jobboard/direct-v1`, columns only appended), `/data/jobs.csv`, `/api/jobs`, `/api/status` | public |

## Where each blueprint piece goes

| Blueprint | Lands in | Notes |
|---|---|---|
| `data/companies.csv` roster | `data/companies.csv` becomes the roster; `config/companies.yml` is read only if the CSV is missing | columns as specified, plus `board` for Workday sites |
| `scripts/bootstrap_companies.py`, `scripts/validate_companies.py` | `scripts/` (CLIs), logic in `ingest/roster.py` | bootstrap only adds candidates that answer live |
| `scripts/ats/*` fetchers | new workers next to the existing ones: `ingest/recruitee.py`, `ingest/pinpoint.py`, `ingest/hn.py`; SmartRecruiters stays disabled | one worker contract, one URL gate |
| ETag / If-Modified-Since | `ingest/http.py` conditional GET; validators in the ledger's `http_cache` table (migration 0007) | see difference 9 |
| Lever HTML glitch | `ingest/lever.py`: content-type check, retry, fail closed | |
| `scripts/normalize.py`, `ledger.py`, `ingest.py` | `ingest/lineage.py` (lineage id, SimHash, repost, staleness), migration `0007_lineage.sql`, `scripts/ingest.py` wraps `ingest.run` | |
| `state/ledger.parquet` | **SQLite in the release stays the ledger** (see differences); Parquet is the weekly open export | |
| `scripts/build_artifacts.py` | `ingest/artifacts.py` + `scripts/build_artifacts.py`, run inside `ingest.export` so every deploy ships `/v1/*`, feeds, badges | written to `public/` |
| Hourly ingest workflow | `collect-jobs.yml` moves to hourly (`17 * * * *`) with tier A every hour and tier B on `utc_hour % 4` | Railway keeps its 4 slots |
| `pr-company-check.yml`, `ci.yml` | `.github/workflows/` | |
| Manifests, LICENSE, AGENTS.md, CLAUDE.md, server.json, glama.json, gemini-extension.json, `.claude-plugin/` | repo root; web copies built by `ingest/manifests.py` | |
| Worker (MCP + curl) | `worker/` (TypeScript, Vitest) | deployed by the owner (`MANUAL_STEPS.md`) |
| WebMCP | `web/index.html` form attributes, `web/assets/webmcp.js`, `config/webmcp_tokens.json` | |
| `/stats`, charts, OG card | `scripts/weekly_stats.py` → `public/stats/`, `public/og/` | |
| Weekly receipts, orphan `data` branch | `.github/workflows/weekly-receipts.yml` | |
| SKILL.md | `skills/local-resume-job-scout/` + symlinks | |
| Benchmark | `benchmark/` | |

## Deliberate differences from the blueprint

1. **Workday stays on.** The blueprint defers Workday. The owner approved it on 2026-12-20 and 12 boards
   run today (robots.txt honoured, 429s respected, a failed list page fails the board closed). Removing a
   working, approved source would lose about 940 open roles.
2. **Closures need two consecutive clean absences.** Today a job closes after one successful fetch without
   it (mass drops already need 3 runs). The blueprint's rule is stricter, so it's adopted. The existing
   mass-drop guard is kept as well: nothing existing gets weaker.
3. **The ledger is SQLite, not Parquet.** The owner asked on 2026-12-20 for all data to live on GitHub
   with a 30-day main database and an archive. That's built and running. Parquet is produced weekly for
   open use (DuckDB-WASM), as the blueprint wants, from the same SQLite.
4. **Workers stay synchronous.** The existing `PoliteClient` already does robots.txt, per-host spacing and
   backoff. Rewriting it for asyncio and HTTP/2 would risk the live pipeline for a speedup the run time
   doesn't need (an hourly tier-A run is about 2 minutes). Per-ATS concurrency is enforced as per-host
   spacing.
5. **User-Agent.** It becomes `JobsBoardDev/1.0 (+https://jobsboard.dev/about; open-ats-index)` as
   specified. It's honest and has no personal data; robots.txt rules are matched against it.
6. **SmartRecruiters stays disabled.** Its robots.txt disallows all agents except LinkedInBot. The
   blueprint's adapter exists (`ingest/smartrecruiters.py`) and switches on if that changes.
7. **The benchmark only measures what it may fetch.** Logged-out LinkedIn and Indeed search pages and
   Workday HTML shells are scraping targets. The owner's standing rule is "public documented APIs only;
   no scraping", and LinkedIn and Indeed's terms forbid automated access. The harness measures
   jobsboard.dev, MeetFrank's documented AI API, and single status probes of Jobo (401) and StableJobs
   (402). The excluded targets are listed in `benchmark/README.md` with the published figures the
   blueprint cites. They aren't measured.
8. **Recruitee, Pinpoint and HN** are added only where robots.txt allows our User-Agent. Each is checked
   and recorded in `ATTRIBUTION.md` before it's enabled.

9. **HTTP validators live in the database, not `state/http_cache.json`.** A 304 means "unchanged since the
   data you hold". Keeping the validators in the same SQLite file as the data guarantees that pairing: if
   a run's database isn't stored (failed, or superseded by the other scraper), its validators vanish with
   it, so a later 304 can never hide jobs the stored database lacks.

## Cost and limits

Unchanged from `docs/costs.md`: GitHub (Actions, releases, Pages) for $0, Cloudflare Free in front,
Railway the only paid part. The Worker runs only on `/mcp` and the five CLI routes; everything else is a
static file.
