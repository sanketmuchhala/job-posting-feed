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
| 3 | Discovery manifests, LICENSE, AGENTS.md, registry files | done | pytest 537 passed / 3 skipped; `scripts/validate_manifests.py`: manifests ok (also in CI) | (phase 3 commit) |
| 4.1 | Worker scaffold, routes, cache | done | vitest 11 passed; `wrangler deploy --dry-run`: 6.07 KiB (2.31 KiB gz), no bindings but ORIGIN | (4.1 commit) |
| 4.2 | Stateless MCP server, 6 tools | done | vitest 32 passed (initialize both versions, rubric, all 6 tools, delta sync, cursor, output-schema conformance); bundle 801 KiB / 129.5 KiB gz | (4.2 commit) |
| 4.3 | curl mode, Markdown negotiation, Worker tests, Cloudflare docs | done | vitest 46 passed; real-data render through the bundled Worker (/ai table, list_fresh_jobs); bundle 809.6 KiB / 132.4 KiB gz | (4.3 commit) |
| 5 | Frontend: badges, Atom links, WebMCP | done | pytest 553 passed / 3 skipped (13 frontend/WebMCP); npm 47 passed; real-data export renders; visual check in a browser not done (no browser run in this session) | (phase 5 commit) |
| 6.1 | Weekly stats, 5 SVG charts, OG card | done | tests/test_weekly_stats.py 14 passed; real-data run (14,252 open roles, 171 employers) rendered and checked visually (Quick Look); PNG needs rsvg-convert (CI installs it, not run locally) | 3bdb76c |
| 6.2 | Weekly receipts workflow, Parquet on `snapshots` branch | done (runs 50617071480 and 50705430072 green) | tests/test_export_snapshot.py 2 passed; real-data snapshot 14,252 rows: jobs.csv.gz 0.8 MB, jobs.parquet 0.9 MB (zstd, read back with pyarrow); workflow YAML parses | (6.2 commit) |
| 7.1 | SKILL.md + symlinks | done | tests/test_skill.py 6 passed (frontmatter, <500 lines, procedure, guardrails, both symlinks, served at the AI-catalog URL by a real build) | (7.1 commit) |
| 7.2 | Token-cost benchmark | done (own targets only) | tests/test_benchmark.py 13 passed (robots, redirects, 401/402, challenge, tokens, spacing, cookies, no third-party content in results, chart, readiness); live run on jobsboard.dev only: /v1/ai.md 19.6 KB, 6,493 o200k tokens, 10/10 jobs, ~649 tokens/job; /mcp http_405 (Worker not deployed). Third-party targets not run: owner decision (MANUAL_STEPS 7) | (7.2 commit) |
| 8.1 | README + launch kit | done | README hero (badges, quick links, curl/MCP/one-click/skill/raw data, DuckDB query, /stats chart, benchmark teaser, 1-line PR guide); docs/launch/{show-hn,registry-submissions,social-and-outreach}.md; every live URL in the hero checked (200) except the Worker routes (not deployed) | (8.1 commit) |
| 8.2 | Full E2E verification | done | see "Final verification" below | 6369799 |
| 9 | Audit P1 + P2 fixes (AUDIT_REPORT.md section 5) | done except roster re-sector (no evidence) and Worker redeploy (owner approval) | see "Audit fixes" below | 70fcb6a … this commit |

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
- 6.1: scripts/weekly_stats.py reads the SQLite ledger (main + optional archive), not a Parquet ledger (the
  ledger stays SQLite, see Phase 1); output goes to web/stats and web/og layout (site root is web/, not site/).
  Charts are hand-written SVG (no plotting dependency), palette validated with the dataviz validator; every chart
  has a data table on the page. Lifespan and velocity show an explicit empty-state note until enough closures exist.
- 6.2: the open-data branch is `snapshots`, not `data`: the release tag `data` already exists and git resolves
  tags before branches, so raw.githubusercontent.com/.../data/latest/... would be ambiguous. pyarrow is not a
  project dependency; the weekly workflow adds it with `uv run --with pyarrow`. /stats is generated weekly and
  copied into Pages by jobboard.yml from the branch's site/ folder (not committed to main).
- 7.2: the benchmark honours robots.txt in code (a disallowed target is recorded, not fetched) because the standing
  rules forbid scraping; Jobo and StableJobs URLs are left null instead of guessed; tiktoken is added per run with
  `uv run --with tiktoken`, not as a project dependency. Third-party targets were not run (owner decision).
- 8.1: launch docs use placeholders filled from live stats.json, not the blueprint's example numbers; registry
  statuses (Smithery, PulseMCP, prices) are the blueprint's claims, labelled as unverified. `curl` examples use
  `-sL` (http→https redirect). The Glama listing URL from the blueprint 404s until the server is claimed, so
  the footer links the Glama directory for now. Lifespan groups need n ≥ 30 (blueprint), was 5.
- 5: the existing board (filters, slider pager, footer counts) is kept; additions: longevity badge per job
  (tier.js, same thresholds as ingest/lineage.py), "hide evergreen / recycled" toggle in URL state, static
  source and the API (`hide_stalled`), agent quick bar, Atom/JSON/llms.txt discovery links, footer links incl.
  Glama, the search row as a declarative WebMCP form, `assets/webmcp.js` (document.modelContext only), Origin
  Trial meta tags from config/webmcp_tokens.json (none until the owner registers) and the 21-day expiry guard.
- 4.2: hand-written stateless JSON-RPC over Streamable HTTP (no SDK, no Durable Objects): POST returns
  application/json, notifications 202, GET/DELETE 405. Zod 4 schemas give inputSchema/outputSchema. The
  2026-07-28 specifics (Mcp-Method/Mcp-Name headers, ttlMs on tools/list) follow the master prompt; check them
  against the published spec text when deploying. index-compact gained `h` (hours since first seen) for
  list_fresh_jobs' hour window: 328,688 B gzipped with all 7,396 roles.
- fix 3: still cancelled at 15 min. The log showed fetching ended at the 240 s budget, then 11 silent minutes:
  the single end-of-run upsert of every fetched job. Every seen job was reclassified and re-enriched each hour
  (deterministic, unchanged inputs), and matching a new job ran one query per same-company candidate (~n²/2 for
  a never-fetched board). Fixes: skip classify/enrich when content and versions are unchanged (3,000 unchanged
  jobs: 0.9 s), candidate filter inside SQL (3,000 new jobs on one board: 9.7 s -> 4.6 s), and store per board so
  the budget covers storing. Regression tests for each.
- fix 2: the next run also timed out. Local repro on a live-DB copy: one hourly shard (319 boards) brought
  18,843 new jobs from the grown roster; post-fetch stages took 11 s, the fetch overran its budget while inserting,
  and the fixed overhead (download, archive, VACUUM, integrity check, xz, upload) was already ~5.5 min. Fixes: xz
  preset 6 -> 3 (300 MB DB: 34 s -> 10 s locally), fetch budget 360 -> 240 s (hourly runs), per-stage timing logs.
- fix: the first live run with the 1.3 pipeline (run 50611980855) hit the 15-minute runner limit after fetching:
  re-enriching all ~18k jobs for stack tags plus the first lineage pass. Nothing was stored (failed runs upload
  nothing). Fixes: word-set prefilter in stack_tags (identical output on 1,500 real jobs, 15 → 0.78 ms/job),
  SimHash over the first 300 role-specific words, and at most 6,000 rows of each backfill per run. Post-fetch
  stage on the live DB copy: 23 s (was ~90 s). The deploy migrates its throwaway DB copy before export.
- 3: every manifest is generated by `ingest/manifests.py` (identical copies by construction). GitHub Pages serves
  the extensionless `/mcp/server-card` as octet-stream, so the Worker (phase 4) also answers it with
  `application/json`. Registry submissions (MCP Registry DNS/HTTP namespace proof, Glama claim, Gemini gallery)
  are owner steps in MANUAL_STEPS.md.
- 2.2: `collect-jobs.yml` is now "Hourly ingest" (file name kept: run history and the Railway/GitHub docs refer
  to it). Tier A hourly, tier B every 4 h (sha256 shard); Railway fetches all boards every 6 h.
  `pr-company-check.yml` live-probes only changed roster rows. `ci.yml` (renamed "ci") already ran ruff, pytest, npm.
- 2.1: `ingest/artifacts.py`, called by `ingest.export`. Scope is classified CS/tech roles. Generic
  "software engineer" titles map to category "other" (the blueprint has no generic bucket; never guessed).
- 1.3: migration 0008 (lineage_id, lineage_loc, simhash, missed_polls, repost_count_90d, stack_tags,
  ai_coding_tools, job_reopens, pipeline_meta). Closures need two consecutive clean misses (was one).
  ENRICH_VERSION 1.3 re-enriches every job once (stack and AI-tool tags). Lineage backfill of the live
  database: ~3 ms per job, about a minute for 18k jobs, once.

## Final verification (2026-12-20)

All commands run locally on the committed code; the data checks use the newest stored database
(`main-20261220T1618Z.db.xz`, written by scheduled run 50648469671 on d212499).

| Check | Command | Result |
|---|---|---|
| Python tests | `uv run pytest -v` | 593 passed, 3 skipped (Postgres tests need `TEST_POSTGRES_URL`) |
| Lint | `uv run ruff check .` | clean |
| Manifests | `uv run python scripts/validate_manifests.py` | ok |
| Roster | `uv run python scripts/validate_companies.py data/companies.csv` | 800 rows, 0 format errors |
| Origin Trial | `uv run python scripts/check_origin_trial.py` | no tokens configured (owner step) |
| Frontend tests | `npm test` | 47 passed, 0 failed |
| Worker tests | `cd worker && npm test` | 46 passed (4 files) |
| Worker types | `cd worker && npm run typecheck` (`tsc --noEmit`, src and tests) | 0 errors |
| Worker bundle | `npx wrangler deploy --dry-run` | 809.58 KiB / 132.44 KiB gzip |
| Export | `python -m ingest.export` on the stored DB | 25,501 active jobs, 6.8 s |
| Compact index | gzip of `v1/index-compact.json` | 340,051 B (budget 350,000); 6,767 freshest of 10,497 CS roles fit |
| Feeds / SVG | XML parse of every feed, chart, badge, sitemap | 109 feeds, 5 charts, 103 badges, 0 errors |
| Markdown feeds | ai/fresh-24h/remote/h1b `.md` | no HTML, every row ends in a direct https link |
| Shards | `v1/jobs/*/*.json` | 10,497 |
| Weekly stats | `scripts/weekly_stats.py` | 10,497 open roles, 115 employers; 5 SVGs + OG SVG (PNG in CI) |
| Live collection | scheduled run 50648469671 | stored in 513 s (fetch 296, enrich backfill 85, lineage 41, pack 74) |
| Weekly receipts | dispatched run 50617071480 | all steps green; snapshots branch serves Parquet with `access-control-allow-origin: *` |
| Live URLs | curl of 19 static URLs on jobsboard.dev | all 200; `/mcp` 301 and `/ai` 404 at the time (the Worker has since been deployed: see below) |

Not verified here: the Worker in production (needs the owner's Cloudflare login), the comparative benchmark
(owner decision), visual checks of the board in a real browser, and Postgres-backed tests.

Commits: `git log --oneline 352818e^..HEAD`.

## Audit fixes (2026-12-21)

The P1 and P2 items of AUDIT_REPORT.md, one commit each, all pushed to `main`:

| Item | Commit | Result |
|---|---|---|
| Search coverage (P1-1) | 70fcb6a | Compact index format 2 holds all 12,948 roles in 328,033 B gz (snapshot 2026-12-20); `v1/index/{category}.json` hold every role; Worker and WebMCP read the category file or merge them when the full index is trimmed. `index-compact.json` stays format 1 (6,325 roles) until the new Worker is deployed |
| MCP 63.8 % (H1) | bfd365b | Not a false positive: 409 roles (3.2 %) at 104 of 163 employers name the Model Context Protocol. Real false positives fixed (Cursor in customer lists, 42 roles); MCP context window 120 chars; employer and role shares both shown |
| /about (P1-2) | 4d53091 | Crawler identity, polling policy, sources, disclaimer, opt-out and contact; in sitemap and footer |
| unregisterTool (P1-3) | 0a1b32c | Removed; tools go away only when their registration signal aborts |
| Declarative filters (P1-4) | b6dd1bf | Category, level, work mode, visa, posted-within and hide-stalled inside `#board-form`, synced both ways |
| JD cap (P1-5) | 0815996 | 0 of 32,490 descriptions over 4,000 chars (was 1,024, max 4,005) |
| Lever EU (P1-6) | e517776 | `eu/{slug}` roster tokens read from api.eu.lever.co; ≥ 1.0 s between Lever requests |
| Homepage payload (P1-7) | 077c27c | `data/board/cs.json` 862 KB gz first, `other.json` 1.17 MB only for non-CS views (was `data/jobs.json` 2.57 MB) |
| Benchmark walls (P2-6) | e63c643 | jobo_mcp `http_401`, stablejobs `http_402`, measured live |
| Glama (P2-1) | 8e43e3d | README badge (rated A) and listing link; footer already linked |
| Roster sectors (P2-4) | none | No deterministic evidence: the bootstrap source dropped its industry column, and the 4 rows with curated industry text ("Health insurance", "IoT", "Defense technology", "Logistics technology") match no sector. 673 rows stay `other` rather than guessed |

Live on 2026-12-21: `/mcp` answers `tools/list`; `/ai` 302s browsers and serves Markdown to agents; `/about/`,
`/stats/` and `/mcp/server-card` 200; the Official MCP Registry lists `dev.jobsboard/jobs`; Glama lists the server.

Verification on this commit: `uv run pytest -v` 707 passed, 3 skipped (Postgres); `ruff check .` clean;
`validate_manifests.py` ok; `validate_companies.py data/companies.csv` 800 rows, 0 errors; `python -m ingest.export`
on main-20261220T1704Z.db 32,490 jobs; `weekly_stats.py` on the same DB exit 0; `npm test` 77 passed; Worker vitest
55 passed; `tsc --noEmit` 0 errors (src and tests).
