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

## Production setup (done 2026-12-20)

| Piece | Where | Credential |
|---|---|---|
| Postgres 18 | Railway project `jobboard`, service `Postgres` (TCP proxy for GitHub Actions) | owner role, migrations only via `python -m db.migrate` |
| API | Railway service `api` (`Dockerfile.api`, Gunicorn), auto-deploys from main: https://api-production-4b2d10a7.up.railway.app | `api_reader` (SELECT only, `db/readonly_role.sql`) |
| Collection | GitHub Actions `Collect jobs` (03:23, 09:23, 15:23, 21:23 UTC; expiry at 03:23): pulls Postgres into a local SQLite working copy, collects there, publishes it back in one transaction (`db/copy_to_postgres.py --replace`) | secret `COLLECTOR_DATABASE_URL` in environment `collector` (database owner) |
| Snapshot | GitHub Actions `Publish snapshot`, 30 min after each collection: exports `data/jobs.json`/`jobs.csv` and deploys Pages | secret `SNAPSHOT_DATABASE_URL` (`api_reader`) |
| Site | GitHub Pages at https://jobsboard.dev, `Deploy jobboard` on `web/**` pushes | repository variable `JOBBOARD_API_BASE` |

The job history was copied once from the old pipeline's SQLite cache by the manual `Bootstrap Postgres
(one-time)` workflow (`db/copy_to_postgres.py`: refuses a non-empty target, checks row counts and an
(id, apply_url) fingerprint, then runs ANALYZE).

Why the working copy: the collector issues ~15 queries per job; straight into Railway from a GitHub
runner that took over an hour (the first attempt was cancelled and rolled back), locally it takes seconds
and each bulk copy about a minute. Edits made directly in Postgres during a run (for example with the
review CLI) would be overwritten by that run's publish; make them between runs.

Collection runs on GitHub's runners, whose IPs several Workday tenants answer with 429. Those boards
fail for that run without closing any jobs. Running the collector from Railway as a cron service
would likely avoid that; it was not set up.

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
