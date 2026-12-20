# Jobboard: GitHub Automation and Learning Roadmap

**Status:** Proposed implementation. This document changes no running services or workflows.

**Goal:** Collect employer jobs through GitHub Actions, serve current data directly through a read-only API, deploy website code independently, and learn GitHub through small, reviewable changes.

**Architecture decision:** A completed scrape must not trigger a website or API deployment. The collector updates a persistent hosted database; the already-deployed API reads that database; the browser requests updated results. GitHub Releases provide optional backups/downloads, not the live serving path or mandatory restore point for every collection.

This replaces the earlier Release-backed design that rebuilt the static website after every collection.

## 1. Current state and the RTX comparison

The current jobboard workflow combines tests, database restoration from Actions cache, ingestion, enrichment, expiry, export, and GitHub Pages deployment. Its browser loads the deployed `data/jobs.json` file. That file changes only when a new Pages artifact containing it is published; `cache: "no-cache"` does not make it query the database.

The RTX tracker primarily reads a Railway API: the browser tries `/api/check`, then `/api/status`, and finally a saved repository snapshot. It refreshes stock information every 60 seconds. Fresh API responses do not require a website deployment. Its collector/checking workflow and Pages workflow are separate.

Jobboard already contains a read-only WSGI API with `/api/jobs`, `/api/taxonomy`, and `/api/health`, plus Docker/Postgres configuration. Its current frontend still reads static JSON. The existence of these files does not establish that the API or database is deployed on a public host.

Target flow:

```text
Scheduled Actions collector -> employer ATS APIs -> persistent hosted Postgres
Browser -> read-only HTTPS jobs API -> the same Postgres database
UI merge -> tests -> GitHub Pages deploy (no ingestion or database dependency)
Backend merge -> tests -> API deployment (no collection required)
Optional snapshot job -> sanitized downloads/backups -> GitHub Release
Issue assigned to an agent -> implementation PR -> checks and human review
```

The browser never connects directly to Postgres and never receives database credentials. GitHub Pages hosts HTML/CSS/JavaScript; the hosted API serves JSON. Collection remains ordinary deterministic Python, with no model call per job.

## 2. Persistent database and API

### Hosting and credentials

Use a hosted Postgres database and a separately deployed Python API service. Railway is the initial hosting target to match the existing RTX operational experience; confirm account access, resource limits, and costs before provisioning. No resources are created by this roadmap.

Separate credentials by responsibility:

- GitHub Actions secret `COLLECTOR_DATABASE_URL`: database writer used only by trusted scheduled/manual collection on `main`; map it to the collector's existing `DATABASE_URL` environment variable.
- API service `DATABASE_URL`: read-only application role. The API cannot insert, update, delete, or migrate tables.
- Migration/admin credential: used only for deliberate schema migrations, never embedded in the website or supplied to PR jobs.
- Website config `API_BASE_URL`: public HTTPS service URL. This is configuration, not a secret.

Require encrypted database connections. Use a provider-supported connection path reachable from hosted Actions; validate access from a disposable workflow without printing the connection string. Keep connection limits bounded for the small API service.

### Reuse the existing API

Extend the current API rather than creating a second parser/query implementation:

- Preserve `/api/jobs` filtering, sorting, pagination, and validated parameters.
- Preserve `/api/taxonomy` and `/api/health`.
- Add `/api/status` for sanitized collection metadata: latest committed data revision, last completed collection time, last successful collection time, health, and feed age.
- Give successful collection updates a monotonically increasing revision. Publish it after the collection's intended database updates complete; never advance it for a failed transaction.
- Use short public response caching, initially 60 seconds for status and job queries. The API reads only committed data.
- Do not run collection or schema migrations in HTTP request handlers. The current one-time request-path migration behavior must be removed for the production read-only role and replaced with an explicit migration command.
- Serve the WSGI app through a production server behind HTTPS; do not expose the development `wsgiref` server publicly. Add a dedicated API container/start command instead of reusing the Docker image's current collector default unchanged.
- Keep the API independent of GitHub Release availability. A Release outage must not stop job browsing.

Use normal additive migrations for the shared database. Existing rows, first-seen dates, classifications, manual overrides, and source outcomes must survive the move. Validate row counts and representative records during migration.

### Bootstrap and recovery

The first deployment imports the existing trusted SQLite state into Postgres through a reviewed one-time migration. If no trusted state exists, explicitly approve an empty bootstrap and initial collection. A network error or missing Release must never silently bootstrap an empty production database.

Use provider-managed/private database backups as the primary database disaster-recovery mechanism. Document restore ownership, backup retention, and a restore drill. Public Release snapshots are supplementary exports, not substitutes for a verified private backup of operational state.

Only one production scheduler owns collection. When Actions takes over, disable the Docker service's independent scheduled ingestion to prevent duplicate collection. Keep Docker as a local development option.

## 3. GitHub workflows and learning responsibilities

### A. Collect jobs — no deployment

Create `.github/workflows/collect-jobs.yml` with workflow name **Collect jobs**.

- Trigger manually and every six hours at 03:23, 09:23, 15:23, and 21:23 UTC.
- Use `23 3 * * *` and `23 9,15,21 * * *`; identify the nightly run from its triggering cron expression, not the runner's actual start hour.
- Manual input: `refresh` (boolean, default false) for an explicit expiry pass.
- Run only trusted code on `main`; serialize collection with `cancel-in-progress: false`. Use a database-level collection lock as well, preventing overlap with accidental external/manual writers.
- Grant `contents: read` by default. Ordinary ingestion needs database access, not repository write or Pages permissions.
- Install frozen dependencies and run the collector's preflight checks.
- Connect to persistent Postgres; do not restore a disposable SQLite database from Actions cache.
- Run existing ingestion, normalization, validation, deduplication, enrichment/backfill, and the scheduled/manual expiry pass.
- Keep prior records for boards that fail. A fetch failure is not evidence that every job on that board closed.
- Persist source outcomes, measured counts, and the completed revision in the database.
- Write the Actions summary and optional sanitized diagnostic artifact.
- Finish without invoking deployment, calling Pages APIs, or committing generated data to trigger another workflow.

A degraded collection may preserve old data for failed sources while updating successful sources. If all sources fail or integrity checks fail, record the failure without replacing the last successful feed timestamp. Keep existing committed jobs readable.

Actions cache is limited to performance optimizations such as dependency downloads. It is not the production database or authoritative job-data store.

### B. Deploy website — no collection

Create `.github/workflows/deploy-pages.yml` with workflow name **Deploy jobboard**.

- Trigger on UI/deployment-config changes merged to `main`, plus manual dispatch.
- Do not trigger on collector completion. No `workflow_run` edge from collection to Pages is needed in this architecture.
- Build the static website and inject its public API base URL.
- Validate relative links, the separate Import page, frontend syntax, and mocked browser behavior.
- Upload and deploy the Pages artifact using the `github-pages` environment.
- Grant only `contents: read`, `pages: write`, and `id-token: write`.
- Serialize deployments and skip obsolete queued UI commits so an older build cannot overwrite a newer deployment.
- Do not fetch employer endpoints, export the production database, or require production database credentials to build the UI.
- Keep the last good website live if deployment fails.

Website deployment does not make old data fresh. Display the API's collection timestamps rather than the website deployment time.

### C. Check pull requests

Create `.github/workflows/ci.yml` with workflow name **Check jobboard**.

- Run on PRs targeting `main` and relevant source/config/workflow pushes to `main`.
- Use `contents: read` only. No production database secrets, publishing credentials, live ingestion, or deployments.
- Install frozen dependencies; run Ruff and deterministic pytest fixtures.
- Test SQLite and Postgres behavior, explicit migrations, and the production API's read-only database role.
- Check JavaScript syntax, HTML references, API/query contracts, safe apply URLs, and workflow syntax.
- Run desktop/mobile and light/dark browser smoke tests with mocked API responses.
- Provide one stable **Required checks** status for branch rules. Mandatory browser checks must not silently skip on hosted CI.
- Never execute untrusted PR code with elevated credentials through `pull_request_target`.

### Backend deployment and optional snapshot automation

Backend changes have their own deployment lifecycle. Add a separately scoped API deployment workflow or the hosting provider's verified GitHub integration; it runs after backend changes pass checks, not after each scrape. Document the production entry point and deployed commit. A data-only update does not restart or rebuild the API.

If snapshot publication is enabled, use a separate nightly/manual job with `contents: write` only for its publication step. It must not redeploy the website or API. Additional automation exists because it has a concrete responsibility, not to make every collection run perform unrelated work.

GitHub token event behavior still matters for optional bot commits: `GITHUB_TOKEN` pushes generally do not start another push workflow. Core collection-to-browser freshness deliberately has no dependency on such events.

## 4. Browser and Import-page behavior

Replace the static-data-only path with the existing jobs API:

1. On initial load, fetch taxonomy, status, and the first page of filtered jobs.
2. Search, filters, sorting, and pagination request `/api/jobs`; preserve shareable URL state and translate supported legacy filter links deliberately.
3. Poll `/api/status` every 60 seconds while the tab is visible. Pause polling in hidden tabs and check again when the tab becomes visible.
4. When the data revision changes, refresh the current results once. Preserve filters, search text, selection, and scroll where possible; clamp invalid page numbers if the result set shrank.
5. Provide an explicit Refresh action. Never call the collector from an ordinary browser refresh.
6. Display last successful collection time and a stale warning after 12 hours. API cache plus polling should expose committed new data in approximately two minutes under normal conditions, without a new deployment.

Serve structured API errors without exposing internals. Keep already displayed results visible during a temporary request failure and label them as previously loaded. A static snapshot fallback may be offered as explicitly stale; it must never appear as a successful live response.

Keep stable JSON/CSV download links on the Import page through read-only API export endpoints or a public data store populated by the collector. Define the export source and generation timestamp explicitly. Filtered exports use the same validated query semantics as browsing, with bounded streaming/size limits; they must not accidentally export only the first pagination page.

Configure CORS for the public Pages origin and documented public-data consumers. No database URL, GitHub token, or private API credential belongs in frontend JavaScript. Public API reads must have appropriate request limits and caching.

## 5. Releases: optional downloads and recovery snapshots

Releases remain useful for learning, auditing, and downloading a dated feed, but they are no longer the live database path.

An optional nightly/manual snapshot publishes a separate Release tagged `feed-<UTC timestamp>-<Actions run ID>`:

| Asset | Purpose |
|---|---|
| `jobs.json` | Dated portable website/feed export |
| `jobs.csv` | Dated spreadsheet download |
| `manifest.json` | Revision, generation time, source outcomes, counts, and checksums |
| `jobs.db` | Optional reviewed SQLite export of public job data, not the production Postgres database |

Create a draft Release, upload and validate all assets, then publish it. Treat published snapshots as immutable. Retain 30 complete snapshots and protect explicitly pinned recovery/download snapshots.

The manifest records version, data schema, collection revision, UTC generation time, source commit, producer run ID, health, measured counts, source outcomes, and exact asset sizes/SHA-256 checksums. A snapshot failure must not undo a successful collection or interrupt the live API.

Public Releases expose their files. Exclude credentials, connection strings, `.env`, database roles/permissions, private review notes, resume/application data, and unreviewed logs. An optional SQLite export is a sanitized portable data product; do not upload a raw production database dump and describe it as harmless public data.

The existing compact feed format and any separately agreed Customize-Resume import contract remain distinct interfaces. Do not silently replace either while adding API-backed browsing.

## 6. Visibility, GitHub practice, and coding agents

Each collector summary reports actual values:

```text
Boards: configured / succeeded / failed
Jobs: fetched / new / updated / closed / quarantined / active
Database: completed revision and last successful collection time
Health: healthy / degraded / failed, with sanitized per-source reasons
Snapshot: optional Release link, or not requested
Deployment: not needed for a data refresh
```

Record per-board durations and distinguish empty successful responses from failures. After two consecutive failed collection runs, create/update one `collector-health` issue; avoid duplicate issues per run/company. Grant `issues: write` only to that job. Resolve it after recovery.

Use GitHub features through small, explicit tasks:

| Feature | Practical jobboard use |
|---|---|
| Issue forms | Broken listings and employer requests with reproduction details |
| Labels/milestones | Separate UI, ingestion, API, data, and infrastructure work |
| Projects | Planned → In progress → Review → Done |
| Feature branches/PR templates | Behavior, tests, screenshots, and rollback notes |
| Actions summaries/artifacts | Collection reports and reproducible CI diagnostics |
| Releases | Inspect/download optional dated snapshots |
| Rulesets | Require checks and PRs; block force pushes/deletion on main |
| Dependabot | Weekly Python and Actions dependency PRs |
| CODEOWNERS | Request review for workflows, database migrations, and adapters |
| Coding agents | Implement bounded Issues on reviewable branches |

For a solo repository, require checks and PRs without an impossible self-approval requirement. Add one human approval/CODEOWNER review when another maintainer is available. Verify account/repository feature availability before promising enforcement or agent access.

Agent tasks should specify fixture examples, protected files, test commands, and acceptance criteria. Start with a malformed-response regression test, an employer adapter, mobile accessibility, or a CI fix. Agents maintain code; scheduled collection remains deterministic Python. Keep production database/deployment credentials out of agent tasks and do not enable autonomous merges initially.

## 7. Phased implementation and acceptance

### Phase 1 — Database and API foundation

- Provision the approved hosting resources and separate migration/writer/reader roles.
- Migrate trusted existing data; verify identities, first-seen history, overrides, and counts.
- Remove request-path migrations; deploy the read-only API with a production WSGI server.
- Add collection revision/status metadata, HTTPS/CORS, and bounded caching.
- Acceptance: API reads persisted jobs; reader credentials cannot write; invalid/unavailable database access produces safe errors; no migration or scraping occurs on a GET.

### Phase 2 — Independent frontend and collection

- Wire the website and Import page to the API/export source.
- Split collection and Pages workflows; remove collection-to-deployment coupling.
- Retire automatic triggers on the old combined workflow at cutover to avoid duplicate collection/deployment.
- Make Actions the sole production scheduler; disable the independent Docker ingestion loop in production.
- Acceptance: a controlled collection changes browser results without a new Pages/API deployment; a UI deployment makes zero employer API requests; empty and stale states are honest.

### Phase 3 — GitHub checks and operational recovery

- Add deterministic CI, PR/issue templates, ownership, Dependabot, and supported branch rules.
- Add health summaries/issues and a database restore runbook.
- Demonstrate one UI rollback, one backend rollback, and one provider backup restore in a safe environment.
- Acceptance: failing required checks block merging, PR jobs receive no production secrets, duplicate collectors are prevented, and failures preserve previously committed data.

### Phase 4 — Optional snapshots and agent learning

- Add reviewed nightly/manual Release snapshots, retention, and download documentation.
- Create the learning Project and finish one bounded agent task through a PR where account features permit.
- Acceptance: snapshot publication/restore drills are tested without making Releases a dependency of live browsing; the agent PR passes normal checks and human review.

## 8. Test and rollout checklist

- [ ] Initial trusted-state migration and explicit empty bootstrap are tested.
- [ ] Actions can reach hosted Postgres using writer credentials without printing secrets.
- [ ] API reader role cannot write or migrate; browser cannot obtain database credentials.
- [ ] Successful/degraded/all-failed collections update status and preserve data correctly.
- [ ] Nightly expiry selection works even when the schedule starts late.
- [ ] A new committed data revision appears in the existing website without any deployment.
- [ ] Polling preserves filters, handles changed counts, pauses in hidden tabs, and labels stale results.
- [ ] UI-only deployment performs zero collection/expiry/export-database operations.
- [ ] Search/filter/pagination and complete CSV/JSON export semantics match.
- [ ] API timeout, CORS, HTTP errors, invalid parameters, and fallback states are tested.
- [ ] Optional Release publication failures do not affect collection or API availability.
- [ ] No collector workflow completion triggers Pages/API deployment.
- [ ] Required pytest/Ruff/browser checks pass on hosted CI before cutover.

Keep the old deployed website available until the API-backed version passes smoke tests. A rollback may temporarily restore the clearly dated static-feed version, but must not silently claim that its data is live. Database rollback/restoration is an explicit operational action; it is never hidden inside a UI deployment.

## References

- Token event behavior: https://docs.github.com/en/actions/concepts/security/github_token
- Workflow triggers: https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow
- Coding-agent tasks: https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/kick-off-a-task
- Local references: RTX `assets/app.js` API-first reads and polling; jobboard `api/app.py`, `api/server.py`, `api/params.py`, `docker-compose.yml`, and the combined workflow.

**Implementation boundary:** roadmap only. Provisioning, database migration, workflow edits, API/frontend changes, agent assignments, and deployment require separate implementation requests and reviewed changes.
