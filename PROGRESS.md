# Progress: agent-native jobsboard.dev build

Master prompt of 2026-12-20, phases 0–8. Each milestone is committed and pushed. Mapping and deliberate
differences from the blueprint: [docs/architecture-plan.md](docs/architecture-plan.md). Account steps
for the owner: [MANUAL_STEPS.md](MANUAL_STEPS.md).

| Phase | Milestone | Status | Verification | Commit |
|---|---|---|---|---|
| 0 | Audit, PROGRESS, MANUAL_STEPS, architecture plan | done | baseline: pytest 409 passed / 3 skipped; npm 39/39; ruff clean | 352818e |
| 1.1 | `data/companies.csv` roster + bootstrap/validate | done | bootstrap probed 1,021 candidates: 723 verified and added, 124 needs_review, 174 invalid (not added); roster 800 rows, 160 tier A; validate: 0 errors | 778f650 |
| 1.2 | Fetchers: ETag cache, Lever HTML guard, Recruitee, Pinpoint, HN | done | pytest 446 passed / 3 skipped; live smoke: HN 108, Recruitee 763, Pinpoint 805 records through the gate in 7 requests | 851a4e5 |
| 1.3 | Lineage, SimHash, repost ledger, staleness, stack/AI-tool tags | done | pytest 515 passed / 3 skipped; `scripts/ingest.py --limit-boards 15 --dry-run`: 15/15 boards, 393 jobs, 18 requests, 0 quarantined | (1.3 commit) |
| 2.1 | Static artifacts: /v1, Markdown, CLI txt, Atom, badges | done | pytest 527 passed / 3 skipped; real-data export (18,086 jobs, 7,396 CS): index-compact 317,186 B gzipped (all 7,396 rows, budget 350,000), jobs.json 450 KB gz, 7,396 shards, 78 Atom feeds (all parse), 72 badges (< 500 B), 4.7 s | (2.1 commit) |
| 2.2 | Workflows: hourly ingest, PR company check, CI | done | pytest 528 passed / 3 skipped; workflow YAML parses; hourly cron `17 * * * *` (03:17 also runs expiry) | (2.2 commit) |
| 3 | Discovery manifests, LICENSE, AGENTS.md, registry files | pending | | |
| 4.1 | Worker scaffold, routes, cache | pending | | |
| 4.2 | Stateless MCP server, 6 tools | pending | | |
| 4.3 | curl mode, Markdown negotiation, Worker tests, Cloudflare docs | pending | | |
| 5 | Frontend: badges, Atom links, WebMCP | pending | | |
| 6.1 | Weekly stats, 5 SVG charts, OG card | pending | | |
| 6.2 | Weekly receipts workflow, Parquet on `data` branch | pending | | |
| 7.1 | SKILL.md + symlinks | pending | | |
| 7.2 | Token-cost benchmark | pending | | |
| 8.1 | README + launch kit | pending | | |
| 8.2 | Full E2E verification | pending | | |

## Phase 0 log

- Read the blueprint (all 1,815 lines; 1,546–1,815 are citations and embedded images).
- `git status` clean on `main` at 84087d8; remote `origin` is `sanketmuchhala/jobboard`; one other remote
  branch (`codex/api-first`), already merged.
- Runtimes: Python 3.12 (uv 0.13.7), Node 26.13, npm 11.20, git 2.50, wrangler 4.159. Not installed
  locally: `rsvg-convert` (CI installs `librsvg2-bin`) and `duckdb` (not needed: SQLite + pyarrow).
- Commands: `uv run ruff check .`, `uv run pytest` (409 passed, 3 skipped: Postgres tests need
  `TEST_POSTGRES_URL`), `npm test` (39 passed).

## Phase 1 log

- 1.1: `scripts/bootstrap_companies.py --target 800 --db <live main db>` probed 1,021 boards from tolara-atlas,
  state-of-ats-2026, pupila and jobclaw (ingest.verify_companies.verify: HTTP 200, ≥1 job, ≥1 direct URL,
  ≥1 CS job, Greenhouse name match). Only "verified" boards were added. Tiers: the 160 boards with the most
  open CS jobs are tier A.
- 1.2: conditional GET, Lever HTML guard, Recruitee / Pinpoint / HN workers, HN link liveness buckets.
- 2.2: `collect-jobs.yml` is now "Hourly ingest" (file name kept: run history and the Railway/GitHub docs refer
  to it). Tier A hourly, tier B every 4 h (sha256 shard); Railway fetches all boards every 6 h.
  `pr-company-check.yml` live-probes only changed roster rows. `ci.yml` (renamed "ci") already ran ruff, pytest, npm.
- 2.1: `ingest/artifacts.py`, called by `ingest.export`. Scope is classified CS/tech roles. Generic
  "software engineer" titles map to category "other" (the blueprint has no generic bucket; never guessed).
- 1.3: migration 0008 (lineage_id, lineage_loc, simhash, missed_polls, repost_count_90d, stack_tags,
  ai_coding_tools, job_reopens, pipeline_meta). Closures need two consecutive clean misses (was one).
  ENRICH_VERSION 1.3 re-enriches every job once (stack and AI-tool tags). Lineage backfill of the live
  database: ~3 ms per job, about a minute for 18k jobs, once.
