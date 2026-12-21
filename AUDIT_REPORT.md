# AUDIT_REPORT.md: zero-trust audit of jobsboard.dev against the blueprint (Phases 0–8)

- **Audited:** `origin/main` at `3fd7f40` (= the Phase 8 commit `6369799` plus one automated history row), 2026-12-20.
- **Method:** every item was checked against source files, freshly built artifacts, real test runs and live HTTP
  requests. PROGRESS.md and commit messages were not trusted.
- **Clean copy:** the code was exported with `git archive origin/main` into a scratch directory, so uncommitted
  work in the local checkout could not affect results (see A1).
- **Data:** artifacts were built from the newest stored database, `main-20261220T1704Z.db.xz` (12,948 open CS
  roles).

Verdicts: ✅ DONE (VERIFIED) · ⚠️ PARTIAL / DEFECTIVE · ❌ MISSING · 👤 MANUAL EXTERNAL.
Several ⚠️ items are **deliberate, documented owner decisions** rather than bugs; they are marked *(decision)* and kept
out of the fix queue unless the owner wants the blueprint behaviour back.

---

## 1. Executive completion scorecard

**Re-scored 2026-12-21 after the fix commits `70fcb6a` through `8e43e3d` and the docs commit (section 6).** The 2026-12-20 scores are kept in
section 6 for comparison.

| Domain | ✅ | ⚠️ | ❌ | 👤 | Items |
|---|---|---|---|---|---|
| A Repo, git hygiene, guardrails | 6 | 0 | 0 | 0 | 6 |
| B Direct-ATS supply and fetchers | 9 | 3 | 0 | 0 | 12 |
| C Classifiers, fingerprinting, ledger | 9 | 1 | 0 | 0 | 10 |
| D Static artifacts and workflows | 8 | 1 | 0 | 0 | 9 |
| E Discovery manifests and governance | 8 | 0 | 0 | 0 | 8 |
| F Cloudflare Worker (MCP + curl) | 7 | 1 | 0 | 0 | 8 |
| G Frontend and WebMCP | 6 | 1 | 0 | 0 | 7 |
| H Weekly /stats, charts, OG, Parquet | 4 | 1 | 0 | 0 | 5 |
| I SKILL.md and benchmark | 5 | 0 | 0 | 0 | 5 |
| J README and launch kit | 4 | 1 | 0 | 0 | 5 |
| K Live deployment status | 2 | 1 | 0 | 1 | 4 |
| **Total** | **68** | **10** | **0** | **1** | **79** |

- **Code completion (✅ ÷ non-manual items):** 68 / 78 = **87.2 %** strictly verified (was 74.4 %). Counting each ⚠️ as
  half done, it is **93.6 %** (was 87.2 %).
- **Launch readiness (✅ ÷ all items):** 68 / 79 = **86.1 %** (was 73.4 %).
- **Of the 10 ⚠️ items:**
  - 7 are owner decisions: B4 (SQLite validators, sequential fetching), B12, C4, D8, H4, K3, and J2's fill-at-launch numbers.
  - 3 remain open:
    - **F5:** the full-coverage search is committed and tested, but the deployed Worker predates it. It needs
      `npm run deploy` (owner approval), then `INDEX_FORMAT = 2`.
    - **G1:** the homepage now loads 862 KB gz, not 2.57 MB. It is still not the compact index, because the board
      filters on fields that index does not carry (section 6).
    - **B2:** two named seed sources are unused.
- **P2-4 (673 `sector=other` rows) is unchanged on purpose.** There is no deterministic evidence to re-sector them
  (section 6).

---

## 2. Live diagnostic outputs

### Git

| Command | Result |
|---|---|
| `git status --short` (local checkout) | ` M MANUAL_STEPS.md`, ` M ingest/artifacts.py`, ` M ingest/manifests.py`, ` M web/assets/styles.css`, ` M web/index.html`, `?? ingest/seo.py`: in-progress work by another agent (SEO pages, last written 14:05 local), **not part of this audit and not touched** |
| `git branch -vv` | `* main 6369799 [origin/main: behind 1]` |
| `git rev-list --left-right --count origin/main...HEAD` | `1 0`: **0 unpushed commits**; origin's extra commit is the automated `history: github collection stored 2026-12-20T16:57:41Z` |
| `git branch -a` | `main`, `origin/main`, `origin/snapshots` (orphan open-data branch), `origin/codex/api-first` (older, merged earlier) |
| `git log` | all 23 Phase 0–8 commits from `352818e` to `6369799` are on `origin/main`; no rewritten history on `main` (only the orphan `snapshots` branch is force-pushed, by design) |

### Tests and validators (clean copy of `origin/main`)

| Command | Exit | Result |
|---|---|---|
| `uv run pytest -v` | 0 | **593 passed, 3 skipped**. The skips (`tests/test_api.py:212`, `tests/test_copy_db.py:59`, `tests/test_postgres.py:34`) need `TEST_POSTGRES_URL` |
| `uv run ruff check .` | 0 | clean |
| `scripts/validate_manifests.py` | 0 | `manifests ok` |
| `scripts/validate_companies.py data/companies.csv` | 0 | `800 rows; 0 format errors` |
| `scripts/check_origin_trial.py` | 0 | `no Origin Trial tokens configured (nothing to check)` |
| `cd worker && npm test` | 0 | **4 files, 46 passed** |
| `cd worker && npx tsc --noEmit` (+ `-p tsconfig.test.json`) | 0 / 0 | 0 errors |
| `npx wrangler deploy --dry-run` | 0 | 809.58 KiB / 132.44 KiB gzip |
| `npm test` (frontend, jsdom) | 0 | **47 passed, 0 failed** |

### Roster (`data/companies.csv`)

- 800 rows; 800 unique slugs.
- **Columns:** exactly `company_slug, company_name, ats_provider, board_token, tier, sector, careers_url, notes`.
- **Providers:** ashby 383, greenhouse 334, lever 71, workday 12.
- **Tiers:** A 160, B 640.
- **Sectors:** other 673, ai-infra 43, fintech 17, enterprise-saas 16, consumer 16, cybersecurity 14, cloud-data 12,
  devtools 9. All 8 tags are used, but **84 % are "other"**.

### Payload build (`python -m ingest.export` on `main-20261220T1704Z.db`, 8.6 s)

| Artifact | Measured |
|---|---|
| `v1/index-compact.json` | **346,062 B gzip** (1,884,652 raw). Under 350,000 (CI budget) and 358,400 (350 KiB). **Headroom: 3,938 B.** Holds 6,332 of 12,948 roles (6,616 trimmed) |
| `v1/*.json` | 7 (`jobs`, `index-compact`, `fresh-24h`, `companies`, `stats`, `meta`, `schema`) + `v1/jobs.jsonl` |
| `v1/jobs/*/*.json` | 12,948 shards; median 4,981 B, p95 5,301 B, max 9,472 B |
| `v1/*.md` | 4 (`ai`, `fresh-24h`, `remote`, `h1b`) |
| `v1/cli/*.txt` | 3 (`ai`, `fresh`, `h1b`) |
| `feeds/*.xml` / `feeds/company/*.xml` | 9 / 100; **0 XML parse errors** (with sitemap and badges) |
| `badges/*.svg` / `badges/company/*.svg` | 3 / 100; largest 525 B |
| `stats/charts/*.svg` (`scripts/weekly_stats.py`) | 5 |
| `og/*.svg` | 1 (`stats-2026-W51.svg`, 1200×630) |
| `og/*.png` | 0 locally: `rsvg-convert` is **not installed on this Mac**. The **live** `https://jobsboard.dev/og/stats-2026-W51.png` is a valid PNG, **1200×630** (rendered in CI) |
| Board payload `data/jobs.json` | 11,925,311 B raw / **2,381,838 B gzip** (what the homepage downloads; see G1) |

### Grep results (repo minus `.git`, `node_modules`, `.venv` and the blueprint)

| Pattern | Real hits |
|---|---|
| `TODO\|FIXME\|XXX\|NotImplementedError\|COMING SOON\|stub` | **none in code**. "placeholder" appears only as HTML input placeholders and SQL "?" placeholders, plus `MANUAL_STEPS.md:82` / `README.md:11` (Glama badge comment) |
| `<owner>\|<repo>\|YOUR_TOKEN\|REPLACE_ME` | **none**. `example.com` only in tests and the URL-gate docs. Launch docs use deliberate `<N>`/`<x>` fill-ins (`show-hn.md` 5 lines, `social-and-outreach.md` 4 lines) |
| `navigator.modelContext\|provideContext\|clearContext\|unregisterTool\|requestUserInteraction` | **`web/assets/webmcp.js:153` calls `mc.unregisterTool(...)`** on `pagehide` when present (G6). Others: a test mock (`web/tests/webmcp.test.mjs:25`) and a test asserting absence (`tests/test_frontend_webmcp.py:74`) |
| `fake job\|ghost job scam\|scam job\|fraudulent\|lying employer` | none outside tests that assert their absence (`tests/test_skill.py:51`, `test_artifacts.py:131`, `test_weekly_stats.py:152`, `test_frontend_webmcp.py:111`) |
| `openai\|anthropic\|gemini\|litellm\|langchain` in `scripts/`, `ingest/` | **no SDKs or API calls**. Hits are skill-tag dictionary words (`ingest/enrich/stack.py:11,60,66,161`) and the Gemini manifest generator |
| Tracked secrets / dumps (`\.env\|\.pem\|\.key\|state/raw\|node_modules`) | only `.env.example` (intended) |
| 15 largest tracked files | blueprint 849,889 B; `worker/package-lock.json` 111,451; `data/companies.csv` 110,728; `reports/company_verification.json` 62,284; `uv.lock` 51,043; `config/taxonomy.yml` 43,042; `scripts/weekly_stats.py` 34,576; `reports/roster_counts.json` 26,102. **No multi-MB raw dumps** |

### Live checks (2026-12-20)

| Check | Result |
|---|---|
| `curl -sI https://jobsboard.dev/` | 200, Cloudflare in front, `cf-cache-status: DYNAMIC` |
| `curl -sI https://jobsboard.dev/v1/meta.json`, `/v1/index-compact.json` | `cf-cache-status: DYNAMIC`: **Cache Rule #1 not active yet** |
| `POST /mcp initialize` | negotiated `2026-07-28`, `serverInfo.name: dev.jobsboard/jobs` |
| `tools/list` | 6 tools; every input parameter has a description; all have `outputSchema` and `readOnlyHint: true` |
| `tools/call` | `search_jobs`, `get_job`, `list_fresh_jobs` (24 h: 13 roles), `get_company_ghost_stats` (stripe), `search`, `fetch` all return real data with direct ATS URLs. An invalid `sort_by` returns a clean `isError` validation message |
| `curl -s jobsboard.dev/ai` | ANSI table, 347 roles; browser UA → `302 /?tag=ai` |
| MCP Registry `GET /v0/servers?search=dev.jobsboard` | `dev.jobsboard/jobs` is listed |
| `dig TXT jobsboard.dev` | `v=MCPv1; k=ed25519; p=…` present |
| `https://glama.ai/mcp/connectors/dev.jobsboard/jobs` | 200, title "jobsboard.dev - MCP Connector \| Glama" |
| `https://jobsboard.dev/about` (the URL in the crawler User-Agent) | **404** |
| GitHub repo topics | `[]` (none set) |
| `gh run list` | Hourly ingest, Deploy jobboard and ci all `success` today |

---

## 3. Item-by-item verification matrix

### Domain A: repo baseline, git hygiene, guardrails

| ID | Verdict | Evidence |
|---|---|---|
| A1 | ✅ DONE | 0 unpushed commits; nothing modified in the working tree. The earlier uncommitted SEO work was reviewed and committed (1820609). The only untracked path is `.claude/worktrees/`, another session's git worktree (not part of the repo) |
| A2 | ✅ DONE | `.gitignore` blocks `.env`, `.env.*` (keeps `.env.example`), `*.key`, `*.pem`, `.dev.vars`, `node_modules/`, `.venv/`, `__pycache__/`, `state/`, `data/*`, `*.db*`. Largest tracked file is the 850 KB blueprint; no dumps |
| A3 | ✅ DONE | PROGRESS.md: 6.2 rows show runs 50617071480 and 50705430072; 8.2 is `6369799`; live Worker, MCP, `/ai`, Registry and Glama recorded ("Audit fixes"). MANUAL_STEPS steps 3–5 marked done; the Worker redeploy step is new |
| A4 | ✅ DONE | No TODO/FIXME/NotImplementedError/`<owner>`. The Glama badge placeholder is replaced by the live badge (8e43e3d). The `<N>` fill-ins in `docs/launch/` are intentional (J2) |
| A5 | ✅ DONE | No LLM SDK or API in ingestion (grep above). `worker/wrangler.jsonc` has no KV binding. Pages are GitHub Pages (`jobboard.yml:77,81`), not Cloudflare Pages. Only free Cloudflare features are documented (`docs/cloudflare-setup.md`). The board's `$0` hosting is described in `docs/costs.md` |
| A6 | ✅ DONE | No auto-apply or resume upload. The skill keeps the resume local (`skills/local-resume-job-scout/SKILL.md` guardrails). Fetchers send no auth or cookies (`ingest/http.py:42`); the benchmark is logged-out, robots-first (`benchmark/run_benchmark.py:7-8`). No defamation labels (grep and 4 tests) |

### Domain B: direct-ATS supply and polite fetchers

| ID | Verdict | Evidence |
|---|---|---|
| B1 | ✅ DONE | 800 rows (> 500), exact columns, A 160 / B 640. Tier B is due when `utc_hour % 4 == shard` (`ingest/roster.py:33,160`). All 8 sector tags are used (673 are "other"; see P2-4) |
| B2 | ⚠️ PARTIAL | `scripts/bootstrap_companies.py:8-11,39-40` seeds from `tolara-atlas`, `state-of-ats-2026`, `FranRom/pupila` and `jain777/jobclaw-skills`. It dedupes by (provider, token) (`:87`) and adds a board only after a live 200 plus parse (`:13,93`). **`storesignalhq/ats-job-boards` and `top-50-ai-companies.csv` are not sources** |
| B3 | ✅ DONE | `ingest/roster.py:30-31,116-117`: providers/sectors allowlists, duplicates, format. `scripts/validate_companies.py:82` adds `--diff-only` live probing, used by `pr-company-check.yml:31` |
| B4 | ⚠️ PARTIAL *(decision)* | `User-Agent` exact; its contact URL `https://jobsboard.dev/about` now serves the crawler page (4d53091, live 200, tested against the build). Backoff, Retry-After and conditional GET as before. Remaining by decision: validators in SQLite, sequential sync client with per-host intervals |
| B5 | ✅ DONE | `ingest/greenhouse.py:19` `content=true&pay_transparency=true`; `html.unescape` twice before tag stripping (`ingest/normalize.py:67-68`); `pay_input_ranges` cents ÷ 100 (`ingest/enrich/salary.py:103-104`); work model from location/structured fields (`ingest/enrich/work_mode.py`). Test: `tests/test_normalizer.py:14`. Concurrency per B4 |
| B6 | ✅ DONE | `ingest/ashby.py:18` `includeCompensation=true` (conditional GET); `workplaceType` and structured comp tiers (`:43-47`); direct apply URL. Responses are parsed in memory; `data/*` and `state/` are git-ignored |
| B7 | ✅ DONE | `mode=json` paging, JSON content-type retry then fail-closed. **EU:** roster token `eu/{slug}` → `api.eu.lever.co`, apply URL `jobs.eu.lever.co` (`ingest/lever.py` `api_url`). **Spacing:** `ingest/http.py` `HOST_MIN_INTERVAL` ≥ 1.0 s for both Lever API hosts, even without robots.txt (e517776; `tests/test_ats_parsers.py`) |
| B8 | ✅ DONE | `ingest/recruitee.py:3,17,27,73`: `/api/offers/`, JSON content-type fail-closed, careers/apply URLs, salary, department, tags. Test: `tests/test_ats_parsers.py:121` |
| B9 | ✅ DONE | `ingest/pinpoint.py:3-4,16,26,50`: `postings.json`, `data`, salary, workplace type; no posting date, so `first_seen_at` is used |
| B10 | ✅ DONE (disabled by policy) | `ingest/smartrecruiters.py:4,23-44`: `limit=100&offset=N`; detail calls only for postings not already stored (`known`). **Disabled** because the API's robots.txt allows only LinkedInBot (`ingest/sources.py:45-48`), which honours the no-circumvention rule |
| B11 | ✅ DONE | `ingest/hn.py:4-16,34-55`: Algolia thread discovery, pipe-delimited parsing, `sha256(url) % 24` hourly buckets, 1 req/s per host (`ingest/collect.py:48`), HEAD then `Range: bytes=0-4095` GET on 405. Tests: 404, root-redirect, closed text, 503 → unknown (`tests/test_ats_parsers.py:204-218`) |
| B12 | ⚠️ PARTIAL *(decision)* | Blueprint: Workday disabled in MVP. Actual: **enabled**, 12 boards (`ingest/sources.py:33`; roster workday 12), owner-approved 2026-12-20 with robots honoured and attribution recorded |

### Domain C: deterministic classifiers, fingerprinting, ledger

| ID | Verdict | Evidence |
|---|---|---|
| C1 | ✅ DONE | `jd_markdown` reserves the exact note length (0815996). Measured on 32,490 stored descriptions: max 4,000, 0 over (was 1,024 over, max 4,005). A single long paragraph keeps its head instead of only the note. 48-case boundary sweep 3,950–4,500 in `tests/test_normalizer.py` |
| C2 | ✅ DONE | `canonical_id("greenhouse","acme","123")` → `greenhouse:acme:123` (`ingest/public.py:113`). `REQ_ID` strips `R\|REQ\|AMZ\|JR\|ID` (`ingest/lineage.py:38`), with parenthetical noise and normalisation (`:53`); `sha256(...)[:16]` (`:73`) |
| C3 | ✅ DONE | 64-bit SimHash over 3-word shingles (`ingest/lineage.py:79-80`), `SIMHASH_MAX = 4` (`:33`), same company and location (`:146-158`). Test: `tests/test_ledger.py:73` |
| C4 | ⚠️ PARTIAL *(decision)* | Fail-closed behaviour is implemented: an empty board never mass-closes (`ingest/run.py:64`), the Lever glitch fails closed (`tests/test_ats_parsers.py:73`), and HTTP errors keep jobs. **Storage is release-backed SQLite (main + archive), not `state/ledger.parquet`** (owner's "store on GitHub, $0" design, `docs/costs.md`) |
| C5 | ✅ DONE | `CLOSE_AFTER_MISSES = 2` with `missed_polls` (`db/store.py:303,324-334`), only after clean fetches; empty-board guard (`ingest/run.py:55,64,152`). Test: `tests/test_ingest.py:54` |
| C6 | ✅ DONE | `REAPPEAR_HOURS = 48`, `SUCCESSOR_HOURS = 72` (`ingest/lineage.py:11-16,34-35`), recomputed from timelines (`:185-207`). Tests: `tests/test_ledger.py:113,144` |
| C7 | ✅ DONE | Tiers (`ingest/lineage.py:108-115`), observational note (`:28`), `pipeline_start` (`:124-131`); burn-in exclusion in `scripts/weekly_stats.py` (lifespans). Test: `tests/test_ledger.py:155` |
| C8 | ✅ DONE | `seniority("Software Engineer")` → `unknown` (null in output); `"Senior Software Engineer"` → `senior`. 9 categories (`ingest/public.py` `CATEGORIES`). Comp source `ats`/`description`/null (`:7,79`): live 5,838 / 1,586 / 5,524. Visa `True` 173, `False` 449, `None` 12,326 (explicit sentences only, `ingest/enrich/visa.py:1-14`) |
| C9 | ✅ DONE | Stack dictionary has **298** entries (≥ 250). `cursor` uses a negative lookahead (`ingest/enrich/stack.py:157-158`): verified that "database cursor and pagination cursor" → `[]` and "Cursor editor and Claude Code; MCP servers for LLM agents" → `['claude-code','cursor','mcp']` |
| C10 | ✅ DONE | `tests/test_normalizer.py:14` (double unescape), `tests/test_ats_parsers.py:65,73` (Lever retry and fail-closed), `tests/test_ingest.py:54` (closure), `tests/test_ledger.py:73,113` (SimHash, reposts). Cursor cases are in `tests/test_normalizer.py`; defamation tests in 4 files. **All pass (593/593 non-Postgres)** |

### Domain D: static open-data artifacts and workflows

| ID | Verdict | Evidence |
|---|---|---|
| D1 | ✅ DONE | `v1/jobs.json` meta: `snapshot_ts, etag, total_matching, returned, observational_note` (+ `scope, pipeline_start`). Jobs carry `canonical_id … direct_ats_verified, compensation, liveness`; `direct_ats_verified` is `True` for all 12,948 |
| D2 | ✅ DONE (tight) | No JD in the compact index; the CI-enforced budget holds (`ingest/artifacts.py`, `tests/test_artifacts.py`). Format 1 trims to 6,325 roles at 339,994 B and says so in `meta.trimmed`. Format 2 (`ingest/compact.py`) fits all 12,948 roles in 328,033 B, and the category files carry every role in both cases |
| D3 | ✅ DONE | `fresh-24h.json`, 12,948 shards (median 4.98 KB), `companies.json` with all 9 metrics, `stats.json`, `meta.json`, `jobs.jsonl`, `schema.json` (`$schema` draft 2020-12). JD cap: see C1 |
| D4 | ✅ DONE | `v1/ai.md` YAML frontmatter (`source, generated_at, total_matching, returned, filter, mcp_endpoint, json_endpoint, observational_note`) plus table; 4 files |
| D5 | ✅ DONE | `v1/cli/ai.txt`, `h1b.txt`, `fresh.txt` (92-col ANSI) |
| D6 | ✅ DONE | 9 filtered feeds plus 100 company feeds. Entry `<id>` is `urn:jobsboard:greenhouse:moloco:8235022003` (canonical_id as URN), `<link rel="alternate">` is the direct ATS URL, `<published>` is first seen. 0 XML errors |
| D7 | ✅ DONE | `live-roles.svg`, `repost-rate.svg`, `agent-ready.svg` + 100 company badges; max 525 B |
| D8 | ⚠️ PARTIAL *(decision)* | `collect-jobs.yml` (not `hourly-ingest.yml`): cron `17 0-2,4-23 * * *` + `17 3 * * *` (with expiry) + dispatch. State lives in the `data` release, not `actions/cache`. Gzip budget is enforced in the export. Pages deploy goes through `upload-pages-artifact`/`deploy-pages` (`jobboard.yml:77,81`). **Each run commits a history row to `main`** (`collect-jobs.yml:6,20`, `ingest/cycle.py:73`), against "zero hourly commits" (owner asked for the rtx-tracker pattern) |
| D9 | ✅ DONE | `pr-company-check.yml:31,41` (diff-only live check plus PR comment); `ci.yml:22-35` (pytest, manifests, roster, Origin Trial, Worker typecheck and vitest, frontend tests) |

### Domain E: agent discovery manifests and governance

| ID | Verdict | Evidence |
|---|---|---|
| E1 | ✅ DONE | `/mcp/server-card`, `/.well-known/mcp/server-card.json` and `/.well-known/mcp.json` are byte-identical (sha1 `b8b4caa8ae…`). `name: dev.jobsboard/jobs`; remotes `streamable-http https://jobsboard.dev/mcp`; `supportedProtocolVersions ['2025-11-25','2026-07-28']` |
| E2 | ✅ DONE | `/.well-known/ai-catalog.json` and `/.well-known/ard.json` identical (`ee9e01e768…`); `specVersion 1.0`; entries `mcp-server` and `agent-skill`; `representativeQueries` present |
| E3 | ✅ DONE | `robots.txt` has the exact Content-Signal, `Allow: /` and Sitemap lines. `sitemap.xml` is valid (12 URLs); `llms.txt` is 24 lines |
| E4 | ✅ DONE | No `agent-card.json` anywhere in the built site |
| E5 | ✅ DONE | `LICENSE` (MIT), `AGENTS.md` (51 lines), `CLAUDE.md` (pointer to AGENTS.md). `server.json`: schema `2025-12-11`, name `dev.jobsboard/jobs`, description 93 chars, `remotes`, **no `packages`**. Also `glama.json` and `.claude-plugin/marketplace.json` |
| E6 | ✅ DONE | `gemini-extension.json` → `mcpServers.jobsboard.httpUrl` (no `url`), enforced in `scripts/validate_manifests.py:54-56`; `skills/` at the repo root |
| E7 | ✅ DONE | `spec/index.html`: JobPosting JSON-LD example, optional `/.well-known/jobs.json`, CSV PR line |
| E8 | ✅ DONE | `validate_manifests.py` exits 0; manifest tests are in the passing suite |

### Domain F: Cloudflare Worker

| ID | Verdict | Evidence |
|---|---|---|
| F1 | ✅ DONE | `worker/wrangler.jsonc:9` `nodejs_compat`; no KV. Exact routes `/mcp`, `/mcp/server-card`, `/ai`, `/h1b`, `/remote`, `/fresh`, `/backend` (`:12-18`); no wildcard, tested in `worker/test/routes.test.ts:33-35` |
| F2 | ✅ DONE | `worker/src/cache.ts:2-11,19,66-79`: L1 Map 10 min; L2 `caches.default` 15 min + SWR 300 via `ctx.waitUntil`; UTM/fbclid/gclid stripped |
| F3 | ✅ DONE | `worker/src/mcp.ts:1-10,38-42,65-70,87`: stateless POST, both versions, 405 on GET, `Mcp-Method`/`Mcp-Name` header checks, `ttlMs`; CORS `*` (`src/index.ts:15`). Live `initialize` gave 2026-07-28 |
| F4 | ✅ DONE | `worker/src/tools.ts:137,148-190,209-210`: 6 tools with titles, annotations `{readOnly true, destructive false, idempotent true, openWorld false}` and `outputSchema`. Live: every parameter of all 6 tools has a description; descriptions 151–389 chars |
| F5 | ⚠️ PARTIAL (deploy pending) | All 11 `search_jobs` params as before. Coverage: `worker/src/data.ts` `loadSearchIndex` reads `v1/index/{category}.json` for a category and merges all category files when the full index is trimmed (70fcb6a, vitest). **The deployed Worker predates this**, so live search still sees `index-compact.json` (6,325 of 12,948). `npm run deploy` needs owner approval; then `INDEX_FORMAT = 2` (328,033 B gz, all 12,948 roles) |
| F6 | ✅ DONE | `worker/src/cli.ts:2-14,29-31,102-105,146,165`: CLI UA regex, flags, 92-col ANSI + OSC-8, `text/markdown`, `Vary`, browser 302 (live: `302 → /?tag=ai`) |
| F7 | ✅ DONE | `docs/cloudflare-setup.md:19-29` (Cache Rule expression, 15 min Edge TTL, serve-stale), `:40-47` (rate limit `/mcp`, 30 req / 10 s, block 10 s), `:67-68` (`cf-cache-status` checks) |
| F8 | ✅ DONE | vitest 46/46; `tsc --noEmit` 0 errors (src and tests) |

### Domain G: static frontend and WebMCP

| ID | Verdict | Evidence |
|---|---|---|
| G1 | ⚠️ PARTIAL | Filters as before. The homepage now loads `data/board/cs.json` (12,948 CS roles, 862 KB gz) and fetches `other.json` (1.17 MB) only for non-CS views. It no longer loads `data/jobs.json` (2.57 MB; 077c27c, jsdom and headless-Chrome checked). **Not the compact index**: that index lacks the CS taxonomy, countries, cities, salary currency and period, and page links, all of which the sidebar filters and counts on |
| G2 | ✅ DONE | `web/index.html:13-16`: 4 Atom auto-discovery links |
| G3 | ✅ DONE | The footer on every page links `https://glama.ai/mcp/connectors/dev.jobsboard/jobs` (`ingest/seo.py` GLAMA; test asserts the exact URL) |
| G4 | ✅ DONE | `<!-- origin-trial -->` slot (`web/index.html:19`) filled at build from `config/webmcp_tokens.json`. `scripts/check_origin_trial.py:1-3` fails within 21 days of expiry; runs in `ci.yml:25` and weekly. No token yet (👤, MANUAL_STEPS §6) |
| G5 | ✅ DONE | `#board-form` holds `q`, `sort`, `category`, `seniority`, `work_mode`, `visa`, `posted_within`, `hide_stalled`. Each has a `toolparamdescription` of ≤ 150 chars, and all sync with the sidebar both ways (b6dd1bf; `web/tests/quickfilters.test.mjs`) |
| G6 | ✅ DONE | No `unregisterTool` anywhere in `webmcp.js`. `pagehide` only aborts the registration signal (0a1b32c). The pytest fails on the string, and the JS fake throws if it is read |
| G7 | ✅ DONE | `npm test` 77/77 (was 47); `tests/test_frontend_webmcp.py` in the pytest pass |

### Domain H: weekly /stats, charts, OG, Parquet

| ID | Verdict | Evidence |
|---|---|---|
| H1 | ✅ DONE | `scripts/weekly_stats.py` wrote all 5 SVGs on today's DB (valid XML):<br>• `longevity-breakdown`: n printed.<br>• `pay-visa-transparency`: n printed.<br>• `coding-agent-race`: MCP 63.8 % (employer share, verified genuine; 67.5 % after re-enrichment with the fixed matcher, bfd365b; the role share is now shown too).<br>• `median-lifespan`: honest empty state ("No closed postings past the first observation week yet").<br>• `net-hiring-velocity`: "panel forms … from 2027-01-19".<br>The two empty states are data maturity, not code |
| H2 | ✅ DONE | `og/stats-2026-W51.svg` 1200×630; the live PNG is valid at 1200×630 (CI installs `librsvg2-bin`, `weekly-receipts.yml:29`). Not reproducible locally (no `rsvg-convert`) |
| H3 | ✅ DONE | `stats/index.html` embeds the 5 charts, has `og:image` + `twitter:card=summary_large_image`, methodology notes and Parquet/CSV links; live `/stats/` returns 200 |
| H4 | ⚠️ PARTIAL *(decision)* | `weekly-receipts.yml:9,29,48,51,54,61-74`: Sunday 02:00 cron, librsvg, stats, Parquet + CSV.gz + CC-BY README, Origin Trial check, digest, Pages dispatch. Run 50617071480 green. **The branch is `snapshots`, not `data`**, because the release tag `data` would make `data` ambiguous (`PROGRESS.md:48`) |
| H5 | ✅ DONE | `tests/test_weekly_stats.py` (median and burn-in, constant-panel velocity, SVG validity, OG, wording) passes |

### Domain I: SKILL.md and token-cost benchmark

| ID | Verdict | Evidence |
|---|---|---|
| I1 | ✅ DONE | Frontmatter `name, description (772 chars), license MIT, compatibility, metadata`; body 118 lines. Guardrails: local resume, no auto-apply, observational wording. Steps 1–6 (one more than the spec's 5: "Report"); rubric 40/25/20/15 |
| I2 | ✅ DONE | `.claude/skills/…` and `.agents/skills/…` → `../../skills/local-resume-job-scout` (both resolve in a fresh `git archive`); `/skills/local-resume-job-scout/SKILL.md` live 200 |
| I3 | ✅ DONE | `jobo_mcp` (POST jobs-mcp.jobo.world/mcp) and `stablejobs` (POST stablejobs.dev/api/coresignal/job-search) are configured. Measured live through the harness on q01: `http_401` (71 B) and `http_402` (0 B), recorded and not retried (e63c643) |
| I4 | ✅ DONE | `benchmark/scan_readiness.py:1-5` (`POST https://isitagentready.com/api/scan`, 5 s apart), `render_chart.py`, `README.md` (method, tokenizer, ToS policy) |
| I5 | ✅ DONE | `tests/test_benchmark.py` has 13 tests incl. `:55` robots, `:93` auth/payment walls, `:122` results never contain third-party content, `:147` no cookies; all pass |

### Domain J: README, launch kit, manual readiness

| ID | Verdict | Evidence |
|---|---|---|
| J1 | ✅ DONE | As before, plus the Glama score badge (live SVG, "rated A") in the hero and the listing link at `README.md:94` (8e43e3d) |
| J2 | ⚠️ PARTIAL *(by design)* | `docs/launch/show-hn.md:18-23`: 5 ranked titles, candid comment and checklist. Titles 4–5 and the comment use `<N>` fill-ins from that week's `stats.json`, so no invented numbers |
| J3 | ✅ DONE | `docs/launch/registry-submissions.md` covers:<br>• Official MCP + `mcp-publisher`, Glama, GitHub MCP Registry, skills.sh, MCP Market, Claude Connectors, ChatGPT, the `gemini-cli-extension` topic;<br>• awesome-remote-mcp-servers, the 400×400 Cline icon, cursor.directory, mcpservers.org, Neuronto, awesome-skills;<br>• the skip list: Smithery, PulseMCP, paid fast-tracks |
| J4 | ✅ DONE | `docs/launch/social-and-outreach.md:8,23,36,52,62,74`:<br>• 30-day calendar;<br>• subreddit guardrails (r/ClaudeAI, r/ClaudeCode, r/LocalLLaMA, r/SideProject, Showoff Saturday, r/cscareerquestions, r/ExperiencedDevs);<br>• 6-post X thread and 7-slide carousel;<br>• 4-sentence pitch with all 10 named outlets and creators;<br>• 5 weekly captions |
| J5 | ✅ DONE | MANUAL_STEPS: Worker deploy, Registry and Glama are marked done, the benchmark URLs are filled, and the new Worker-redeploy step is listed |

### Domain K: live deployment status

| ID | Verdict | Evidence |
|---|---|---|
| K1 | ✅ DONE | `gh run list`: Hourly ingest (16:10Z, 16:57Z), Deploy jobboard and ci are `success` today |
| K2 | ✅ DONE | The Worker is deployed. Live `initialize`, `tools/list` and all 6 `tools/call`s work, and `/ai` serves ANSI and 302s browsers. Cache Rule #1 is **not** active (`cf-cache-status: DYNAMIC`); rate-limit rule not verifiable without load-testing (not done) |
| K3 | ⚠️ PARTIAL *(decision)* | The orphan open-data branch exists and is served (`origin/snapshots`; Parquet 200 with `access-control-allow-origin: *`). It is named `snapshots`, not `data` |
| K4 | 👤 MANUAL EXTERNAL | `benchmark/results/` has only `.gitkeep`. The third-party run awaits the owner's ToS decision (`MANUAL_STEPS.md` §7). An earlier jobsboard-only measurement was not committed |

---

## 4. Critical defects, stubs and spec drift

### P0: breaks $0, production, CI or compliance
**None found.**
- CI is green.
- $0: no paid APIs, no KV, no Cloudflare paid features.
- No auth, cookie or CAPTCHA handling.
- No defamation wording.
- Every apply link is a direct employer URL (`direct_ats_verified` true for all 12,948).

### P1: missing or broken blueprint behaviour
1. **MCP and WebMCP search only see half the open roles.**
   - `worker/src/data.ts:87` and `web/assets/webmcp.js:51` search `v1/index-compact.json`, which holds 6,332 of 12,948 roles. The rest are trimmed to fit 350 KB.
   - `search_jobs` answers and `total_matching` silently undercount, mostly long-open roles.
   - Headroom is 3.9 KB, so coverage shrinks as the roster grows.
2. **The crawler's contact URL is broken.** The User-Agent advertises `https://jobsboard.dev/about` (`ingest/http.py:25`), which returns 404. An "honest UA" needs a working contact page.
3. **G6: removed WebMCP API still called.** `web/assets/webmcp.js:153` calls `mc.unregisterTool()`, which the blueprint says never to use.
4. **G5: declarative WebMCP form exposes only keyword and sort.** The category, work-mode, seniority, visa, freshness and stalled filters are not declarative tool parameters.
5. **C1: the 4,000-char JD cap is not strict.** `ingest/public.py:98-100` reaches 4,005 chars.
6. **B7: no Lever EU API host** (`api.eu.lever.co`).
7. **G1: the homepage downloads 2.38 MB gzip** (`data/jobs.json`) instead of the 346 KB compact index.

### P2: polish, placeholders, stale docs
1. **Glama links and badge:** the footer (`web/index.html:110`) and README inspector link (`:94`) point at the directory, and the Glama badge is a comment (`README.md:11`). The listing is live.
2. **Stale PROGRESS.md:** row 6.2 says "not yet run", row 8.2 says "(8.2 commit)", and the final-verification table says `/mcp` 301, `/ai` 404 and Glama 404.
3. **Stale MANUAL_STEPS.md:** steps 3–5 are partly done.
4. **Weak sector tags:** 84 % of the roster is tagged `sector=other` (673/800), which weakens sector filters and stats.
5. **B2 seed sources:** two named sources are not used (`storesignalhq/ats-job-boards`, `top-50-ai-companies.csv`).
6. **I3 benchmark targets:** `jobo_mcp` and `stablejobs` have no URLs.
7. **Uncommitted work in the local checkout:** another agent's SEO work (`ingest/seo.py` + 5 files) is unreviewed and unpushed.

### Documented deviations (owner decisions, no fix unless requested)
- **B4:** request validators are stored in SQLite (`http_cache`), not `state/http_cache.json`.
- **B4:** fetching is sequential and polite, with no HTTP/2 or async semaphores.
- **B12:** Workday is enabled.
- **C4:** the ledger is SQLite in a release, not `ledger.parquet`.
- **D8:** each collection run commits one history row to `main`, the rtx-tracker pattern the owner asked for.
- **H4/K3:** the open-data branch is `snapshots`, not `data`.
- **J2:** launch docs use `<N>` fill-ins instead of invented numbers.

---

## 5. Action plan

### Part 1: automated fixes for Claude Code (in order; push after each)
1. `fix(worker)`: make MCP search cover every open role. Keep `index-compact.json` for the board, and add per-category compact
   shards (`v1/index/{category}.json`, each under budget) that `searchJobs` merges, or a second, slimmer search index.
   Report the true `total_matching`. Add a test that the index holds ≥ 99 % of open roles.
2. `feat(site)`: publish `/about` (crawler identity, contact, opt-out, sources), add it to the sitemap, and test that the
   User-Agent URL is in the build.
3. `fix(webmcp)`: remove the `unregisterTool` fallback (`web/assets/webmcp.js:153`) and rely on the `registerTool`
   signal; extend the test that forbids removed APIs to cover `unregisterTool`.
4. `feat(webmcp)`: add declarative `<select>`/checkbox controls (category, work mode, seniority, visa, freshness, hide
   stalled) to `#board-form` with `toolparamdescription`, kept in sync with the sidebar.
5. `fix(public)`: make `jd_markdown` reserve room for the truncation note so output is ≤ 4,000 chars; add a test.
6. `feat(lever)`: support `api.eu.lever.co` for EU boards (roster flag or host column) and space Lever requests ≥ 1.0 s.
7. `perf(web)`: load `v1/index-compact.json` (or category shards from item 1) first and fetch `data/jobs.json` only when a
   filter needs fields the compact index lacks.
8. `docs`: point the footer and README at `https://glama.ai/mcp/connectors/dev.jobsboard/jobs` and add the Glama badge (if
   the listing exposes one).
9. `docs`: refresh PROGRESS.md (6.2 ran; 8.2 is `6369799`; live Worker, Registry and Glama status) and mark MANUAL_STEPS
   steps 3–4 done.
10. `data(roster)`: re-sector the 673 `other` rows from verified company descriptions (no guessing; leave `other` where
    unknown).

### Part 2: manual steps for Sanket
1. **Review the uncommitted SEO work** in the local checkout (`ingest/seo.py` and 5 edited files) and commit or discard it
   before any other agent pulls.
2. **Cloudflare → Caching → Cache Rules:** create "static-cache" from `docs/cloudflare-setup.md` §1, then check that
   `curl -sI https://jobsboard.dev/v1/meta.json` shows `cf-cache-status: HIT` on the second request.
3. **Cloudflare → Security → WAF → Rate limiting:** add the `/mcp` rule (30 req / 10 s / IP, block 10 s) from §2.
4. **Glama:** confirm the server is claimed under your account at the listing URL, then tell Claude to do Part 1 item 8.
5. **GitHub → repo → About → Topics:** `gemini-cli-extension`, `mcp`, `mcp-server`, `agent-skills`, `claude-code`,
   `webmcp`, `open-data`, `job-board` (none set today).
6. **Chrome Origin Trials:** register jobsboard.dev for WebMCP and put the token in `config/webmcp_tokens.json`.
7. **Benchmark:** decide on the third-party targets (ToS review per `MANUAL_STEPS.md` §7), then run it and commit
   `benchmark/results/`.
8. **Directory submissions:** follow `docs/launch/registry-submissions.md` (slow queues first). The Official MCP
   Registry is already done.
9. **Launch:** Show HN and the social calendar once items 2–8 are done, filling `<N>` values from that week's `stats.json`.

---

## 6. Fix log (2026-12-21)

Each fix is one commit on `main`, pushed before the next was started. The before → after figures come from the same
snapshot (`main-20261220T1704Z.db`: 12,948 CS roles, 32,490 open jobs, 163 employers).

| # | Commit | Fix | Before → after |
|---|---|---|---|
| 1 | 70fcb6a | Compact index format 2 + `v1/index/{category}.json` | MCP/WebMCP search coverage 6,325 → 12,948 roles. Format 2: 328,033 B gz for all roles (budget 350,000; target 280,000 not met). Category files 5.8–204 KB gz. Live once the Worker is redeployed |
| 2 | bfd365b | AI-tool matcher | MCP employer share 63.8 % → 67.5 %, role share 3.16 % → 3.96 %. The figure was real (25/25 samples were the Model Context Protocol); the rise is re-enrichment of stale stored values. Cursor false positives (customer lists) 42 roles removed |
| 3 | 4d53091 | `/about` | UA contact URL 404 → 200 |
| 4 | 0a1b32c | WebMCP | `unregisterTool` calls 1 → 0 |
| 5 | b6dd1bf | Declarative form | named controls 2 → 8 |
| 6 | 0815996 | JD cap | max 4,005 → 4,000; over-cap 1,024 → 0 |
| 7 | e517776 | Lever | EU host unsupported → supported; min spacing 0.5 s → 1.0 s |
| 8 | 077c27c | Homepage data | first download 2.57 MB → 0.86 MB gz |
| 9 | e63c643 | Benchmark | jobo_mcp / stablejobs not configured → `http_401` / `http_402` measured |
| 10 | none | Roster sectors | 673 `other` → 673. No deterministic source: tolara-atlas now has no industry column; the 4 rows with curated industry text match no sector. Nothing was guessed |
| 11 | 8e43e3d | Glama | README badge and link to the live listing |
| 12 | (this commit) | Docs | PROGRESS, MANUAL_STEPS, this report |

Scorecard on 2026-12-20, before the fixes: 58 ✅ / 20 ⚠️ / 0 ❌ / 1 👤 (74.4 % strict, 73.4 % launch readiness).
