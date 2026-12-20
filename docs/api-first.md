# API-first jobs: the first live-data roadmap slice

Built on branch `codex/api-first`, merged into main on 2026-12-20 together with the Railway setup
described under "Production setup" below.

## What the browser does

1. Request configured `{API_BASE}/api/jobs` with the current query/filter/page.
2. Read `{API_BASE}/api/status` for collection health and freshness. On a jobs
   failure, try status for diagnostics before loading the snapshot. Status is
   metadata, not a substitute for missing job rows.
3. Fall back to saved `data/jobs.json`, explicitly labeled as a possibly stale
   repository/site snapshot. Its original generation timestamp is preserved.
4. Retry the live jobs source on future requests; do not permanently stick to a
   snapshot after an outage. Invalid-filter HTTP 400 errors stay visible rather
   than silently returning a different set of snapshot matches.
5. While visible, poll status every 60 seconds. Fetch job rows only if their
   collection revision differs, or the client is recovering from a snapshot.
   Keep the current query and clamp/refetch a page that no longer exists.
6. Manual Refresh performs API reads; it never invokes the collector. Failed
   background reads preserve already displayed results with a stale warning.

There is deliberately no `/api/check` scrape endpoint. RTX needs coordinated
retailer checks; jobboard browsing reads already-collected jobs. The existing
`/api/health` remains the readiness endpoint.

## Backend metadata

Migration `0006_collection_state.sql` adds one independent table. Existing job
columns are unchanged. API GETs never write or migrate anything. `/api/status`
returns `revision`, `last_started_at`, `last_completed_at`, `data_updated_at`
(last successful completed pass), `health`, and `stale` (unknown or older than
12 hours). A query response additionally identifies `meta.data_revision`.
Response generation time is not advertised as the collection timestamp.

`python -m ingest.collect` wraps ingestion, backfill, and optional expiry. It
publishes a successful revision only after all intended operations finish.
An all-failed pass or processing exception preserves the last successful revision
and timestamp. Degraded source runs remain labeled. Postgres collectors use a
session advisory lock as well as workflow concurrency to prevent overlapping
production writers. Previously committed job data remains readable during a run.

## Workflow split

- `Collect jobs` (`collect-jobs.yml`): scheduled every six hours and manual; uses
  persistent Postgres through `COLLECTOR_DATABASE_URL`. It refuses an absent or
  SQLite URL, so no empty runner database becomes production by accident. It
  never deploys Pages. Nightly expiry is selected from the scheduled expression,
  not the possibly delayed runner start hour.
- `Deploy jobboard` (`jobboard.yml`): UI pushes/manual only; copies `web/`, injects
  `JOBBOARD_API_BASE`, optionally carries forward the previously published static
  snapshot, and publishes Pages. It never reads production DB credentials or
  calls employer APIs. Without a valid HTTPS API URL it fails before deployment,
  keeping the currently published site intact. No collection-completion trigger.
- `Check jobboard` (`ci.yml`): unprivileged PR tests/lint/frontend checks. No live
  collection or production credentials.

The snapshot-copy step is only an emergency fallback. It does not make a static
snapshot fresh or update it after every collection. A current API is the live
serving path. Dated Release snapshots/backups and API export URLs are later
roadmap work; they are not a dependency of these reads. Existing Import-page
static feeds may be old until that later export work is configured.

## Production setup (2026-12-20)

Set up like rtx-tracker: a scraper on GitHub Actions and one on Railway, both pushing to this repository.

| Piece | Where |
|---|---|
| Data | release `data`: `main-<stamp>.db.xz` (open jobs + closed in the last 30 days) and `archive-<stamp>.db.xz` |
| GitHub scraper | `collect-jobs.yml` ("Hourly ingest"), :17 every hour: `python -m ingest.cycle --source github` |
| Railway scraper + API | service `api` (`Dockerfile.api`): `ingest.railway_loop` runs the same cycle at 00/06/12/18 UTC and keeps the API's SQLite copy at the newest stored data; gunicorn serves https://api-production-4b2d10a7.up.railway.app |
| Run history | `data/history/YYYY-MM-DD.csv`, one row per run (source, outcome, boards, new/updated/closed, active) |
| Site | `jobboard.yml` exports the newest stored data and deploys Pages; triggered by either scraper |

If both scrapers overlap, the one that finishes second sees a newer stored copy and stores nothing
("superseded" in the history); no write is ever lost. Railway needs `JOBBOARD_GITHUB_TOKEN` (fine-grained,
this repository, Contents and Actions read/write) to store data; without it, it only serves the API.

## Validation

- Backend: `uv run pytest`; `uv run ruff check .`.
- Frontend: `npm test` (jsdom, no live employer traffic).
- Added tests cover status read-only behavior, timestamp preservation, failed
  processing, revision publication ordering, API/status/snapshot fallback, 400
  errors, cancellation, live recovery, hidden-tab polling, and page clamping.
- Real production Postgres role enforcement and Railway/Pages end-to-end behavior
  require configured services; local passing tests do not establish live setup.

## Branch verification results (before the merge)

- Full Python suite: 381 passed, 2 skipped (both require `TEST_POSTGRES_URL`).
- Frontend suite: 39 passed, no skips, using jsdom.
- Ruff and diff whitespace checks: passed.
- No production services, database roles, secrets, repository variables, or Pages
  deployments were changed. Main is untouched; this is code/configuration ready
  for review and the explicit cutover above.
