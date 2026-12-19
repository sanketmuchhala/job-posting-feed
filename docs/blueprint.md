You are building `sanketmuchhala/job-posting-feed`, a brand-new PRIVATE personal job-feed collector repository that discovers and ingests job listings from `https://github.com/jobright-ai` (all ~37 public repositories), normalizes and deduplicates them into a versioned JSON contract (`v1`), and publishes them hourly via GitHub Actions on `ubuntu-slim` to a rolling GitHub Release (`latest-feed`) for local `Customize-Resume` to consume.

## Step 0: Plan Mode First
Inspect this repository (currently empty or freshly initialized) and confirm the local Python/uv/pytest/ruff toolchain. Present a concrete file-by-file plan covering **Milestone 1** and **Milestone 2**, then WAIT for my approval before writing code. Stop again after Milestone 1 with test output and the real classified `jobright-ai` inventory before starting Milestone 2.

## Core Architecture & Non-Negotiable Constraints
- **Private Personal Collector (No Public Redistribution):** Do NOT deploy a public GitHub Pages dashboard or block ingestion behind a public-redistribution gate. Still record detected `license_spdx` and `reuse_status` per source in `sources.json` for transparency, and ingest every supported `jobright-ai` job feed so real listings populate on day one.
- **Pluggable Adapter Boundary:** Place all GitHub/Jobright-specific logic behind a clean `FeedSourceAdapter` protocol (`src/job_feed/adapters/base.py`) so future adapters (SimplifyJobs, SpeedyApply, direct Greenhouse/Lever/Ashby boards) plug into the exact same normalization, deduplication, state, and publishing pipeline without refactoring.
- **Zero LLMs & Zero Recursive Web Crawling:** Ingestion must be 100% deterministic Python. Never execute upstream repo scripts and never follow README directory links into a recursive website scraper.
- **No Commit Spam:** Never append hourly commits to a git branch (8,760 commits/year). Persist collector state and compiled feed artifacts inside a single rolling GitHub Release (`latest-feed`), skipping uploads completely when nothing changed.
- **Tech Stack:** Python 3.12+, `uv`, `httpx`, `pydantic` v2, `markdown-it-py`, `pytest`, `ruff`. Keep the package installable and runnable both locally and inside GitHub Actions.

---

## Milestone 1: Discovery, Multi-Schema Parser, Deduplication & Offline Tests

### 1. Project Layout
Scaffold a clean `src/` layout:
- `pyproject.toml` (`uv`-managed, CLI entrypoint `job-feed`)
- `src/job_feed/models.py` (strict Pydantic v2 models for catalog, raw parsed rows, canonical listings, state, and `v1` export schemas)
- `src/job_feed/adapters/base.py` (`FeedSourceAdapter` interface)
- `src/job_feed/adapters/jobright_github.py` (GitHub REST API org discovery + conditional README fetch)
- `src/job_feed/parsers/markdown_tables.py` (raw-line pipe repair + `markdown-it-py` + HTML table fallback)
- `src/job_feed/normalize.py` (URL canonicalization, Jobright ID extraction, date inference, H1B sponsorship classification, location parsing)
- `src/job_feed/merge.py` (cross-repo deduplication, baseline vs incremental tracking, rolling 7-day disappearance, 90-day retention pruning)
- `src/job_feed/validate.py` (bundle integrity & privacy/hygiene validator)
- `src/job_feed/publisher.py` (deterministic JSON serialization, content-hashed 1,000-record sharding, atomic rolling Release uploader)
- `src/job_feed/cli.py` (CLI commands)
- `tests/` (100% offline pytest suite with mocked HTTP and synthetic/sanitized README fixtures)

### 2. Dynamic Repository Discovery & Conditional Polling (`jobright_github.py`)
- Enumerate ALL public repos under `jobright-ai` via paginated `GET https://api.github.com/orgs/jobright-ai/repos?per_page=100` using `If-None-Match` ETag headers and authenticated `Authorization: Bearer $GITHUB_TOKEN` when present.
- Record for every discovered repo: `repo_id` (stable numeric ID), `full_name`, `name`, `default_branch`, `html_url`, `description`, `archived`, `fork`, `license_spdx`, `pushed_at`, `classification`, `parser_kind`, `health_status`, `is_stale`, `last_readme_commit_sha`, `last_readme_commit_at`, `readme_etag`, `reuse_status`, `last_synced_at`, `last_error`.
- **Dynamic Classification (by content/table structure, NOT hardcoded repo names):**
  - `category_5col`: Standard internship / new-grad repos (`Company | Job Title | Location | Work Model | Date Posted`). Derive metadata (`category`, `role_track`: `internship | new_grad | experienced | unknown`) cleanly from repo metadata + content.
  - `h1b_7col`: H1B table format (`Company | Job Title | Level | Location | H1B status | Link | Date Posted`), e.g. `Daily-H1B-Jobs-In-Tech`. Mark `is_stale = true` if the latest README commit is older than 14 days (preserve its listings with clear freshness metadata).
  - `directory`: Index-only repos like `2026-Internship` that link to other repos/sites without job tables. Register visibly in `sources.json`, do not fail sync.
  - `unrelated`: Software/code repos like `alibaba-MongoShake` with no job tables. Exclude cleanly and document classification in `sources.json`.
  - `unsupported`: Any repo with an unrecognized table structure — keep visible in `sources.json` with diagnostic reason instead of silently dropping it.
- **Efficient Hourly Polling:**
  - Refresh full org catalog daily (or via `--refresh-catalog`).
  - On hourly runs, compare each supported repo's `pushed_at` against saved state; only fetch `README.md` metadata/commit SHA and raw content (via immutable commit SHA + `If-None-Match` ETag) for repos that actually changed.
  - Use serial authenticated requests honoring `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `Retry-After` with bounded exponential backoff (max 3 retries). Never blindly hammer `raw.githubusercontent.com`.

### 3. Hardened Table Parser (`parsers/markdown_tables.py`)
Handle ALL real-world quirks in `jobright-ai` READMEs:
- **CRITICAL — Unescaped Pipe Repair Pre-Pass:** `Daily-H1B-Jobs-In-Tech` contains UNESCAPED `|` characters inside multi-city `Location` cells (e.g., `| ↳ | Data Scientist | Senior | San Francisco, CA | New York City, NY | 🏅 | apply | 2026-05-06 |`). Standard GFM parsers like `markdown-it-py` clamp rows to the header's column count and silently drop trailing cells (`Date Posted`).
  - Before or alongside `markdown-it-py`, detect any data row whose unescaped pipe count exceeds the header column count.
  - For `h1b_7col`, anchor fixed left columns (`Company`, `Job Title`, `Level`) and right-anchor trailing columns (`Date Posted` matching ISO/date pattern, `Link` containing URL/link markdown, `H1B status` matching sponsorship text/emoji), then rejoin surplus middle segments back into `Location` (preserving individual cities in `locations: list[str]`).
  - Apply the same right-anchoring safeguard to `category_5col` (`Date Posted` + `Work Model` on the right) if an unescaped pipe appears in `Location` or `Job Title`.
- **Full Formatting Support:**
  - Parse both Markdown pipe tables (via `markdown-it-py` with `table` plugin) and embedded HTML `<table><tr><td><a href="...">` blocks.
  - Handle escaped pipes (`\|`), HTML entities (`&amp;`, `&nbsp;`, `&#39;`), bold/italic wrappers (`**Company**`), multiple tables within one README, and reordered header columns.
  - Carry forward `current_company` on `↳`, empty, or continuation cells, and **reset `current_company = None` at every table boundary**.
  - Normalize missing optional fields to `"unknown"` (never crash on empty cells).
- **H1B Sponsorship Fidelity:** Preserve the distinction between explicit sponsorship claims vs. historical employer H1B sponsorship badges vs. not stated (`"explicit" | "historical" | "none_reported" | "unknown"`), plus keep `sponsorship_raw`. Never conflate historical sponsorship into a sponsorship guarantee.
- **Malformed Row Accounting & Snapshot Safety Guard:**
  - Reject malformed rows (e.g. missing both title and URL) with per-source `malformed_row_count` and up to 5 diagnostic samples.
  - If a previously healthy source returns an unrecognized table format OR drops unexpectedly to 0 valid rows, **preserve its previous valid listings**, mark `health_status = "degraded"` with the parse error, and do NOT wipe out its active listings.

### 4. Identity, Normalization, Freshness & Retention (`normalize.py`, `merge.py`)
- **Identity & Deduplication:**
  - Primary ID: canonical Jobright job ID extracted from `jobright.ai/jobs/info/<id>` (or equivalent listing path).
  - Fallback 1: `sha256` of normalized posting URL — strip tracking parameters (`utm_*`, `ref`, `source`, `fbclid`, `gclid`, `gh_src`, `trk`) while preserving meaningful job-identifying query parameters (`gh_jid`, `jobId`, `jid`, `req`, `id`).
  - Fallback 2 (only if URL absent): `sha256(norm_company | norm_title | norm_location)`.
  - Deduplicate cross-repo appearances into ONE canonical listing carrying a `sources: list[SourceMembership]` array (repo name, category, role track, repo URL, `first_seen_in_source_at`, `last_seen_in_source_at`). Keep distinct posting IDs for different locations as separate listings.
- **Date Normalization (No Repo-Name Guessing):**
  - Store `source_date_raw`, `posted_date` (`YYYY-MM-DD | null`), `posted_date_precision` (`"day" | "month_day_inferred" | "unknown"`), and `date_inferred` (`bool`).
  - For `Mon DD` dates without a year (e.g. `Dec 29` parsed on `2027-01-02`), infer the most recent calendar date on or before the README commit/snapshot timestamp. Never infer the year from the repository name (`2026-...`).
- **Freshness & 7-Day Rolling Window:**
  - Strictly separate `posted_date`, `first_seen_at`, and `last_seen_at`.
  - Tag initial empty-state seed imports with `is_baseline_record: true` so the first sync is not misrepresented as a flood of newly posted jobs.
  - When a previously active listing disappears from ALL healthy upstream repos that carried it, set `is_active_upstream = false` and `removed_from_source_at = now` (meaning "no longer listed in source", NOT "job closed").
  - Retain inactive listings for **90 days** after `last_seen_at`, then prune them cleanly from state and exports.

### 5. CLI & Live Diagnostic Check (End of Milestone 1)
Implement `uv run job-feed`:
- `discover [--live]` — enumerate `jobright-ai`, classify all ~37 repos, inspect latest README commit timestamps, and print an inventory table showing observed update cadence (without claiming an hourly guarantee).
- `sync --state-file <path> --out-dir <path> [--refresh-catalog] [--force]` — run one sync pass and write the `v1` JSON bundle.
- `validate --out-dir <path>` — run strict Pydantic + privacy/hygiene checks on the generated bundle.
- `inspect-url <url>` — diagnostic command to test a single real `jobright.ai/jobs/info/...` URL (record HTTP status, redirects, presence of JSON-LD / `__NEXT_DATA__` / employer link vs JS/login wall) and write a brief summary into `docs/jobright_url_probe.md` so Milestone 3 in `Customize-Resume` handles JD fetching realistically.

---

## Milestone 2: Versioned `v1` JSON Contract, Atomic Release Publisher & Hourly `ubuntu-slim` Workflow

### 1. Versioned `v1` Output Contract
Sort every exported JSON list deterministically (`first_seen_at DESC`, `id ASC`; sources sorted by `full_name ASC`) with stable key ordering so unchanged runs produce identical SHA-256 hashes:
- `manifest.json`:
  - `schema_version`: `"1.0"`
  - `generated_at` (ISO-8601 UTC)
  - `schedule_label`: `"scheduled hourly (best-effort)"`
  - `stale_after_hours`: `3`
  - `is_baseline_run`: `bool`
  - `content_hash`: SHA-256 over canonical `sources.json`, `recent.json`, and all job shards
  - `counts`: `total_listings`, `active_listings`, `archived_listings`, `recent_7d_listings`, `sources_total`, `sources_healthy`, `sources_stale`, `sources_degraded`, `sources_non_feed`
  - `files`: exact asset filenames, SHA-256 hashes, and record counts for `sources`, `recent`, and `job_shards` (list of `jobs-001-<8char_sha>.json`, capped at **1,000 records per shard**)
- `sources.json`: complete inventory of ALL discovered repositories (active, stale, degraded, directory, unrelated, unsupported) with health, cadence, counts, `license_spdx`, and `reuse_status`.
- `recent.json`: active listings with `first_seen_at` within the last 7 days (excluding baseline-only flood unless active).
- `jobs-NNN-<hash>.json`: all retained listings (active + 90-day archived), split into shards of at most 1,000 listings.
- `collector-state.json`: private collector state (org ETag, per-repo ETags/`pushed_at`/commit SHAs, listing observation timestamps, last valid per-source snapshots for fallback).

### 2. Pre-Publish Validation & Privacy Guard (`validate.py`)
Fail the run before uploading if ANY check fails:
- Every file referenced in `manifest.json` exists and matches its declared SHA-256 and count.
- No duplicate listing IDs across shards; no shard exceeds 1,000 records.
- Zero raw README dumps, zero full job descriptions, zero tokens/secrets, zero resume or personal score fields present in any output JSON.

### 3. Atomic Rolling GitHub Release Publisher (`publisher.py`)
Publish to a single rolling Release tag `latest-feed` (created automatically if absent):
1. Download previous `collector-state.json` and `manifest.json` from `latest-feed` (if the release exists) at the start of the run.
2. Run conditional sync and build + validate the new bundle locally.
3. **No-op check:** If `new_manifest.content_hash == prev_manifest.content_hash` (and `--force` is not set), skip all Release uploads and exit 0 cleanly.
4. **Atomic upload order (never leave the feed empty on mid-run failure):**
   - Upload new content-hashed shard files (`jobs-NNN-<hash>.json`) first.
   - Upload `sources.json`, `recent.json`, and `collector-state.json`.
   - Upload `manifest.json` **LAST** so readers fetching `manifest.json` always resolve valid, already-uploaded shards.
   - Only after `manifest.json` succeeds, delete obsolete `jobs-NNN-<oldhash>.json` assets no longer referenced by `manifest.json`.

### 4. GitHub Actions Workflow (`.github/workflows/sync-feed.yml`)
- Runner: `ubuntu-slim`
- `timeout-minutes: 15`
- Triggers:
  - `schedule: - cron: '17 * * * *'` (UTC, off the top of the hour to reduce Actions queue spikes)
  - `workflow_dispatch` with optional boolean inputs `refresh_catalog` (default `false`) and `force_publish` (default `false`)
- `concurrency`: `group: job-feed-sync`, `cancel-in-progress: false`
- `permissions`: `contents: write`
- Steps: checkout -> setup `uv` + Python 3.12 (with `uv` cache) -> run `job-feed sync` -> run `job-feed validate` -> publish to `latest-feed` via `GITHUB_TOKEN`.
- Document in `README.md`: hourly schedule behavior, GitHub Actions cron drift/60-day inactivity recovery via manual dispatch, `$0` budget tip, and how `Customize-Resume` consumes `latest-feed` using a read-only `FEED_GITHUB_TOKEN`.

---

## Mandatory Offline Test Suite (`tests/`)
Zero live network calls in `pytest` (mock all GitHub HTTP calls via `httpx.MockTransport` / fixtures). Must cover and pass:
1. `category_5col` parsing: linked titles, bold companies, `↳` continuation rows, table-boundary reset, HTML entities, multiple tables, reordered columns, HTML `<table>` cells.
2. `h1b_7col` parsing: **unescaped `|` inside multi-city Locations** (confirming `Date Posted` is NOT truncated and cities split cleanly), escaped `\|`, explicit vs historical H1B sponsorship mapping.
3. Malformed rows counted cleanly without crashing; unrecognized schema or unexpected 0-row parse preserves previous valid snapshot and marks source `degraded`.
4. Directory (`2026-Internship`) and unrelated (`alibaba-MongoShake`) repos classified explicitly and excluded from job rows.
5. Deduplication: same Jobright job ID across 2+ repos merges into 1 listing with multiple `sources`; tracking query params stripped while job-ID query params preserved; distinct posting IDs for different locations stay separate.
6. Date inference: `Dec 29` parsed on `Jan 2` resolves to prior year (never from repo name); `YYYY-MM-DD` stays exact; missing dates map to `unknown`.
7. Freshness & retention: baseline seed flag vs new incremental discovery; disappearance from 7-day upstream README sets `is_active_upstream = false` without deleting; 90-day cutoff prunes expired archived listings; two consecutive identical syncs produce zero duplicates, preserve `first_seen_at`, and trigger the no-op upload skip.
8. GitHub API behavior: `304 Not Modified` ETag cache hits, `pushed_at` skip, `429`/`403` rate-limit backoff handling, partial single-repo failure preserving all other healthy repos.
9. Publisher & validation: shard splitting at 1,000 records, deterministic JSON byte stability, atomic upload ordering (`manifest.json` uploaded last, old shards pruned only after success), privacy validator rejecting leaked README/JD/secret fields.
10. `uv run pytest` and `uv run ruff check` both pass with zero warnings/errors.

Begin in Plan Mode now and present your Milestone 1 & 2 implementation plan.
