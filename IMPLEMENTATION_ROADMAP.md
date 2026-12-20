# Jobboard: GitHub Automation and Learning Roadmap

**Status:** Proposed implementation; no workflow or application changes made by saving this document.

**Goal:** Run a reliable employer-job collector through GitHub Actions, keep its data visibly and durably on GitHub, deploy UI changes without contacting employer APIs, and learn GitHub through small, reviewable changes.

## 1. Current architecture and the problem

The existing `Job board` workflow combines tests, database restoration, ingestion, enrichment backfill, expiry checks, export, and Pages deployment. A UI push therefore runs the collectors before the updated page can publish. SQLite is currently preserved through Actions cache, which can be evicted and is not a durable source of truth.

The RTX tracker demonstrates the useful separation: a scheduled checking bot and a distinct Pages workflow. Reuse that separation, with explicit workflow chaining and durable job snapshots.

Target flow:

```text
Schedule/manual collection -> employer APIs -> validated database + feeds -> GitHub Release
Successful collection      -> deploy that exact snapshot -> GitHub Pages
UI merge into main          -> latest good saved snapshot + new UI -> GitHub Pages
Pull request                -> lint + tests + UI/contract checks -> review -> merge
Issue assigned to an agent  -> proposed implementation PR -> the same checks and review
```

The browser continues to load static JSON and filter jobs locally. It never connects to SQLite or Postgres. Apply links continue to open employer postings. The collector uses deterministic Python and public employer ATS APIs; it does not require an LLM.

## 2. Three workflows

### A. Collect jobs

Create `.github/workflows/collect-jobs.yml` with workflow name **Collect jobs**.

- Triggers: manual dispatch and every six hours at 03:23, 09:23, 15:23, and 21:23 UTC.
- Use two cron expressions: `23 3 * * *` and `23 9,15,21 * * *`. Identify the nightly expiry run from the triggering cron expression, not the runner's actual clock hour; scheduled runs can start late.
- Manual inputs: `refresh` (boolean, default false) and `bootstrap` (boolean, default false).
- Run on the default branch only. Serialize collection with a concurrency group and `cancel-in-progress: false`.
- Grant `contents: write` for publishing snapshots. Do not grant Pages or issue-writing permission until needed.
- Checkout the triggering source commit, install frozen dependencies, and run lint/tests.
- Restore the newest complete, supported feed snapshot from GitHub Releases. Verify its manifest and database checksum before opening it.
- Run existing ingestion, validation, deduplication, and enrichment/backfill commands.
- Run expiry checks on the nightly cron or when `refresh=true`.
- Preserve previously known jobs for employer boards that fail to fetch. A failed request is not proof that every job on that board closed.
- Export active jobs using the existing `jobboard/direct-v1` JSON format and CSV format.
- Take a consistent SQLite backup after database operations finish. Run `PRAGMA integrity_check` against that backup.
- Validate feeds, counts, timestamps, apply URLs, database integrity, and asset checksums before publication.
- Publish a complete snapshot Release only after all validation succeeds.
- Write a concise Actions job summary and upload diagnostics without secrets.

**Bootstrap rule:** if no valid snapshot exists, stop with an actionable error unless `bootstrap=true` was explicitly supplied. Never silently start an empty database because a download, token, or restore failed. The first approved manual run uses bootstrap; subsequent normal runs restore durable state.

A partially failed collection may publish only when at least one configured board succeeded and the prior data for failed boards was retained. Mark that snapshot degraded and include source outcomes. If all boards fail or validation fails, publish nothing and keep the previous good snapshot.

### B. Deploy website

Create `.github/workflows/deploy-pages.yml` with workflow name **Deploy jobboard**.

Triggers:

- Push to `main` affecting `web/**` or this deployment workflow.
- Successful completion of **Collect jobs** through `workflow_run`.
- Manual dispatch, optionally specifying a snapshot tag for rollback.

Behavior:

1. For a collector completion, verify the upstream workflow belongs to this repository, ran on `main`, and concluded successfully. Select the snapshot whose manifest records that exact upstream run ID.
2. For a UI push or ordinary manual dispatch, select the newest complete supported feed snapshot by release publication time. Ignore unrelated software releases.
3. For a rollback, select the explicitly requested retained snapshot.
4. Build from `web/` and the selected `jobs.json` and `jobs.csv` assets. Do not call ingestion, enrichment, expiry, or employer endpoints.
5. Validate the assembled site, including the separate Import page and relative asset/feed links.
6. Upload the Pages artifact and deploy using the existing `github-pages` environment.
7. Record both the UI commit SHA and feed snapshot tag in the deployment summary.

Grant only `contents: read`, `pages: write`, and `id-token: write`. Use a shared deployment concurrency group to serialize publishes, without cancelling an in-progress publish. Before publishing, skip obsolete queued UI commits so an older build cannot overwrite a newer deployment.

If a snapshot is unavailable, invalid, or incompatible, fail before deployment and preserve the currently live website. No automatic fresh ingestion or empty-feed fallback is permitted in this workflow.

Use `workflow_run` for the collector-to-deployer connection. Do not rely on a commit made with `GITHUB_TOKEN` to trigger another push workflow.

### C. Check pull requests

Create `.github/workflows/ci.yml` with workflow name **Check jobboard**.

- Trigger on pull requests targeting `main`; run on relevant source/config/workflow changes pushed to `main` as well.
- Grant `contents: read` only. No publishing, deployment credentials, production data writes, or live employer collection.
- Install frozen dependencies; run Ruff and pytest with deterministic fixtures.
- Validate workflow syntax and exercise publication/deployment logic through mocked GitHub responses.
- Check JavaScript syntax, HTML references, feed contracts, and direct-employer apply links.
- Add browser smoke coverage for desktop/mobile, light/dark mode, filtering, pagination, CSV download, and Import copy controls.
- Make one stable aggregate check, **Required checks**, the ruleset's required status. Expected optional skips must be explicit; mandatory browser checks must not silently skip on hosted CI.

Keep fork PR workflows unprivileged. Do not use `pull_request_target` to execute untrusted PR code with publishing credentials.

## 3. Durable, visible data through GitHub Releases

Publish each validated collection as a separate snapshot Release:

```text
Tag: feed-<UTC timestamp>-<Actions run ID>
Example shape: feed-YYYYMMDDTHHMMSSZ-123456789
```

Create the Release as a draft, upload all assets, verify the asset inventory, and publish it last. Once published, treat snapshot assets as immutable. Never overwrite bytes inside a published snapshot. Snapshot selection must use the `feed-` prefix and supported manifest version, not the repository's generic "latest release" endpoint.

Required assets:

| Asset | Purpose |
|---|---|
| `jobs.db` | Consistent SQLite checkpoint for the next collector run |
| `jobs.json` | Existing compact website feed |
| `jobs.csv` | Spreadsheet feed |
| `manifest.json` | Snapshot identity, provenance, source outcomes, counts, and integrity metadata |

Manifest version 1 contains:

- `manifest_version: 1` and `data_schema: "jobboard/direct-v1"`.
- `snapshot_tag`, UTC `generated_at`, `producer_run_id`, `producer_run_attempt`, and `source_commit_sha`.
- `health`: `healthy` or `degraded`.
- Counts: configured boards, succeeded/failed boards, fetched, quarantined, new, updated, closed, exported active jobs, and companies.
- Per-board outcomes with sanitized errors and last successful observation time.
- Asset descriptors for `jobs.db`, `jobs.json`, and `jobs.csv`: exact basename, byte size, and lowercase SHA-256 checksum.
- Database schema/migration identifiers, so an older collector refuses a snapshot it cannot read.

The manifest does not include a checksum of itself. Hash descriptors refer to the exact uploaded bytes. Restore/download logic follows GitHub API pagination and handles API errors and redirects without leaking authorization headers.

Retain the latest **30 validated snapshots**, protecting any snapshot currently deployed or explicitly pinned for rollback. Run retention only after a new snapshot is published successfully; never delete the only good checkpoint. Actions cache may speed dependency installation or downloads, but Releases are authoritative.

Before the first public database upload, inspect all tables and confirm the checkpoint contains only intended jobboard data. Exclude credentials, `.env`, connection strings, application/resume data, private review notes, and tokens. Keep debug logs out of public assets unless sanitized. Public repository Releases make their uploaded assets publicly downloadable.

This snapshot manifest is internal jobboard infrastructure. It does not replace the website's existing compact JSON schema or silently change any separately agreed Customize-Resume import contract.

## 4. Reliability and observability

Every collector summary should answer:

```text
Boards: configured / succeeded / failed
Jobs: fetched / new / updated / closed / quarantined / exported
Snapshot: tag and Release link, or reason nothing was published
Next action: retry failed sources, investigate validation, or none
```

Use measured counts, not fixed sample numbers. Include per-board durations and validation reasons. Distinguish an empty successful board response from a network failure or unsupported payload.

Record the chosen snapshot's generation time and age in deployment summaries. Add a visible site warning when its feed is more than 12 hours old. A fresh UI deployment must not disguise stale job data by replacing the feed's generation timestamp with the deployment time.

After two consecutive failed collection runs, create or update one issue labeled `collector-health`; avoid one issue per company or repeated duplicate issues. Grant `issues: write` only to that health-report job. Resolve the issue after a successful healthy run. Source failures must not automatically launch an agent with deployment credentials.

GitHub Actions schedules are best effort, not a strict uptime guarantee. Document how to run collection manually and how to restore a disabled schedule. Provide links to Actions, Releases, and the current deployment from the README.

## 5. GitHub learning path

Introduce each feature through a small issue and pull request so its purpose is clear.

| Feature | Concrete jobboard use | Learning outcome |
|---|---|---|
| Issue forms | Report broken links and request an employer | Reproducible requirements and structured triage |
| Labels and milestones | Separate ingestion, UI, data, and infrastructure work | Scope and prioritization |
| Projects board | Planned → In progress → Review → Done | Tracking work across issues and PRs |
| Feature branches and PR template | Describe behavior, tests, screenshots, and rollback | Reviewable changes and Git history |
| Actions | Collection, CI, deployment, summaries, artifacts | Event triggers, permissions, dependencies, debugging |
| Releases | Inspect/download database and feed snapshots | Durable build/data publication and provenance |
| Rulesets | Require CI; block force pushes and branch deletion on main | Safe merging and protected history |
| Dependabot | Weekly Python and GitHub Actions updates | Dependency maintenance through PRs |
| CODEOWNERS | Request review for workflows and ingest adapters | Clear review ownership |
| Coding agents | Implement bounded issues on a branch | Agent instructions, evaluation, and human review |

For a solo repository, require passing checks and PRs without requiring an impossible self-approval. If another human maintainer is available, enable one approval and CODEOWNER review for workflow changes. Verify feature availability for the repository/account before promising ruleset enforcement or coding-agent access.

### Coding-agent boundaries

Add repository instructions describing employer-only sources, direct apply URLs, deterministic validation, tests, and protected files. Give an agent a single issue, concrete acceptance criteria, and fixture examples. It opens a PR; the same CI and review process applies.

Useful first issues:

- Add a synthetic fixture for a malformed ATS response and fix the parser.
- Add an employer through the existing company verification process.
- Improve mobile filter accessibility with screenshots.
- Diagnose a failed CI test and propose the smallest repair.

Agents maintain code. Scheduled collection remains ordinary Python with no model calls per job. Keep publishing and deployment credentials out of agent tasks. Do not enable autonomous merges initially.

## 6. Phased implementation and acceptance

### Phase 1 — Contracts and checkpoint helpers

- Define and validate the manifest and snapshot asset inventory.
- Implement SQLite backup/integrity checks and Release restore/publish helpers.
- Test using a fake GitHub transport; no live publishing from unit tests.
- Acceptance: restore preserves job identities/first-seen history; corrupt, missing, incompatible, or mixed assets are rejected; bootstrap is explicit.

### Phase 2 — Separate collector and deployment workflows

- Introduce collection and deployment workflows while retaining the old workflow for manual recovery only.
- Remove automatic triggers from the old combined workflow at the same rollout step to avoid duplicate collectors.
- Bootstrap/publish one reviewed snapshot and manually deploy it.
- Acceptance: UI-only deployment generates zero employer API calls; successful collection deploys its exact snapshot; failed collection leaves the previous site/data usable.

### Phase 3 — PR checks and repository workflow

- Add deterministic CI, stable required status, PR template, issue forms, ownership, and Dependabot.
- Enable supported branch rules only after the required check has run successfully.
- Retire the old combined workflow after the new flows pass acceptance.
- Acceptance: a deliberately failing fixture blocks a PR; ordinary documentation-only work is not stuck waiting for a skipped required check; secrets are unavailable to untrusted PR jobs.

### Phase 4 — Visibility, recovery, and agent practice

- Add health summaries/issues, feed-age warnings, retention, and a README architecture/runbook.
- Create a learning Project and complete one small issue through a coding-agent PR where the account supports it.
- Acceptance: one data rollback and one UI rollback are demonstrated; a repeated failure updates a single health issue; the agent PR remains subject to the same checks and review.

## 7. Test and recovery checklist

- [ ] Scheduled/manual collection triggers work; nightly expiry still runs when a schedule starts late.
- [ ] A UI-only deploy never invokes ingestion, expiry, or employer HTTP endpoints.
- [ ] The first approved bootstrap works; ordinary restore failure never creates an empty authoritative database.
- [ ] Successful, degraded, all-failed, malformed-response, and rate-limited collections behave as specified.
- [ ] Draft publication failure does not replace the newest complete published snapshot.
- [ ] Hash/size mismatch, missing assets, schema incompatibility, and pagination are tested.
- [ ] Secrets and signed download URLs do not appear in summaries, manifests, logs, or public assets.
- [ ] `workflow_run` validates the upstream repository, branch, workflow, conclusion, and exact run identity.
- [ ] New UI + existing feed, new feed + current UI, and explicit rollback all deploy correctly.
- [ ] Published JSON/CSV contain only active, valid direct-employer listings.
- [ ] Retention preserves the current and pinned checkpoints.
- [ ] Current pytest/Ruff checks and required browser tests pass on hosted CI.

Rollback procedure: keep the existing Pages deployment serving while a replacement is being checked. To undo UI changes, revert the UI commit and redeploy with a known-good snapshot. To undo a bad data snapshot, manually deploy an earlier retained tag and use that checkpoint for the next controlled collection. Do not silently rewrite published snapshot assets.

## References

- GitHub workflow chaining and token event behavior: https://docs.github.com/en/actions/concepts/security/github_token
- Workflow triggers: https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow
- Coding-agent tasks and review: https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/kick-off-a-task
- Existing local references: RTX tracker `check-stock.yml` and `pages.yml`; jobboard's current combined workflow, `ingest/run.py`, and `ingest/export.py`.

**Implementation boundary:** this roadmap authorizes no automatic code changes, repository settings changes, agent assignments, deployments, or publication. Implement each phase through a separate reviewed PR when requested.
