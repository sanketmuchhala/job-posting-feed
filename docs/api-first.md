# API-first jobs: the first live-data roadmap slice

Branch: `codex/api-first`. This is an isolated checkout. No Railway resource has
been provisioned, no database has been migrated remotely, and no live URL has
been guessed. The existing website remains unchanged until this branch is merged
and configured.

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

## Railway and database cutover (required before merging/activating workflows)

1. Create/choose persistent Postgres and migrate trusted existing data using the
   roadmap's reviewed bootstrap process. Never point production at a disposable
   Actions SQLite database. Keep the previous pipeline until this is ready.
2. Apply migrations explicitly with an admin/migration credential:
   `DATABASE_URL=... uv run python -m db.migrate`. Provision a writer role for
   collection and a separate read-only API role. Restrict credentials and require
   provider-supported encrypted connections. Validate collector behavior with
   the chosen role; API startup/readiness must succeed without DDL privileges.
3. Create the Railway API service using `railway.api.json` as its custom config
   path. It selects `Dockerfile.api` and the existing WSGI app under pinned
   Gunicorn 23.0.0. The API image contains no `.env` or job database. This image's
   Gunicorn dependency is pinned in the Dockerfile; the project lockfile is not
   changed. API production startup binds to Railway's `PORT`.
4. Set the API service `DATABASE_URL` to the read-only role. `/api/health` and
   `/api/status` must return 200. Configure the service's GitHub watch paths to
   backend/config/dependency changes; ordinary collection must not redeploy it.
5. Add GitHub environment `collector` and its secret `COLLECTOR_DATABASE_URL` for
   the writer. Add repository variable `JOBBOARD_API_BASE` containing the real
   public HTTPS API origin, with no `/api` suffix. Never embed DB or GitHub
   credentials into browser config. Local `web/config.js` can be set to that
   origin for development; an empty value still selects the saved snapshot.
6. Disable the Docker service's independent production collection loop once
   Actions owns the schedule. Run one manual collection, check the completed
   status revision, and run one Pages deployment.
7. Leave that deployed page open, run another controlled collection, and observe
   new results through API polling without a new Pages deployment or API restart.

Do not merge the workflow replacement before these prerequisites are ready;
without them collection/deployment intentionally fail rather than publishing an
empty or falsely live feed. Provisioning and the live smoke test remain pending
until the owner supplies/configures the hosting resources and URL.

## Validation

- Backend: `uv run pytest`; `uv run ruff check .`.
- Frontend: `npm test` (jsdom, no live employer traffic).
- Added tests cover status read-only behavior, timestamp preservation, failed
  processing, revision publication ordering, API/status/snapshot fallback, 400
  errors, cancellation, live recovery, hidden-tab polling, and page clamping.
- Real production Postgres role enforcement and Railway/Pages end-to-end behavior
  require configured services; local passing tests do not establish live setup.

## Branch verification results

- Full Python suite: 381 passed, 2 skipped (both require `TEST_POSTGRES_URL`).
- Frontend suite: 39 passed, no skips, using jsdom.
- Ruff and diff whitespace checks: passed.
- No production services, database roles, secrets, repository variables, or Pages
  deployments were changed. Main is untouched; this is code/configuration ready
  for review and the explicit cutover above.
