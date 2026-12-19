# jobboard

**Job board: https://sanketmuchhala.com/jobboard/**

One searchable list of every open internship, new-grad and H1B-sponsoring job from the
[jobright-ai](https://github.com/jobright-ai) GitHub job lists, refreshed every hour.

Each hour, a collector reads every public repository in that org and parses the README job tables.
It deduplicates the jobs into one versioned JSON feed (`v1`) and publishes that feed to a rolling
GitHub Release, `latest-feed`, which Customize-Resume reads. The board on GitHub Pages is built from
the same feed.

- **Deterministic.** Plain Python only: no LLMs, no running upstream scripts, and no following links
  out of a README.
- **No commit spam.** The feed and the collector state live in one release. Nothing is committed per
  run, and nothing is uploaded when the content hasn't changed.
- **One link.** The board has search, job-type tabs (internships, new grad, H1B sponsors) and
  filters for role, state or remote, work model, posting date and sponsorship. A filtered view's
  URL can be shared.
- **Sorted by role.** Every title is sorted into one of 22 role families by keyword rules in
  `src/job_feed/roles.py`, for example Software Engineering, Data & Analytics, or Finance, Accounting
  & Tax. Hourly, retail and frontline jobs (sales associates, parts specialists, delivery, customer
  service) are hidden until "Show hourly & retail jobs" is ticked.
- **Importable.** The board serves every open job at stable URLs, rebuilt with each run:
  [`data/jobs.csv`](https://sanketmuchhala.com/jobboard/data/jobs.csv) for spreadsheets (Google
  Sheets: `=IMPORTDATA("https://sanketmuchhala.com/jobboard/data/jobs.csv")`) and
  [`data/jobs.json`](https://sanketmuchhala.com/jobboard/data/jobs.json) for scripts. Any filtered
  view can also be downloaded as a CSV.
- Each source's license and reuse status is recorded in `sources.json`.

## Quick start

```bash
uv sync                                    # Python 3.12, downloaded by uv if needed
export GITHUB_TOKEN=$(gh auth token)       # 5,000 API calls/hour instead of 60

uv run job-feed discover --live            # classify every jobright-ai repo, print the inventory
uv run job-feed sync --state-file state/collector-state.json --out-dir out
uv run job-feed validate --out-dir out
uv run job-feed serve --out-dir out --open # preview the board on http://127.0.0.1:8787
```

To view the hourly feed that GitHub Actions publishes, without syncing locally:

```bash
uv run job-feed pull --out-dir feed && uv run job-feed serve --out-dir feed --open
```

| Command | What it does |
| --- | --- |
| `discover [--live]` | Inventory of every repo: classification, rows, README freshness, observed update cadence |
| `sync --state-file F --out-dir D [--refresh-catalog] [--force]` | One sync pass; writes the v1 bundle |
| `validate --out-dir D` | Integrity, schema and privacy checks; exits 1 on any problem |
| `fetch-state` / `publish` | The Actions steps: restore state from `latest-feed`; validate and publish |
| `pull --out-dir D` | Mirror the published feed locally, checking every hash |
| `build-site --out-dir D [--site-dir S]` | Build the static job board (pages + `data/jobs.json`, open jobs only) |
| `serve [--out-dir D]` | Build the board and preview it on 127.0.0.1 |
| `inspect-url URL [--doc F]` | Probe one jobright job page: is the job description readable without a browser? |

## How a run works

1. **Discover.** One conditional request lists the org (`If-None-Match`). If nothing changed, GitHub
   answers `304` and the run is nearly free. The full catalog, including non-feed repos, is
   re-classified once a day or with `--refresh-catalog`.
2. **Fetch.** Only repos whose `pushed_at` moved are checked. The latest README commit SHA is
   compared with the saved one, and the README is downloaded at that SHA with an ETag. Requests go
   one at a time, honor `Retry-After` and `X-RateLimit-*`, back off at most 3 times, and stop early
   when the API budget runs low.
3. **Parse.** Repos are classified by content: `category_5col`, `h1b_7col`, `directory`, `unrelated`
   or `unsupported`.
   - Unescaped `|` inside locations and company links is repaired by anchoring columns from the left
     and right.
   - `↳` rows inherit the company above, resetting at each table.
   - Malformed rows are counted, with up to 5 samples kept.
4. **Guard.** If a source that worked before returns an unknown format or 0 rows, its previous
   listings are kept and it is marked `degraded`. One failing repo never affects the others.
5. **Merge.**
   - **Identity:** the jobright job ID, else the canonical posting URL (tracking parameters removed,
     job-ID parameters kept), else company + title + location. A job in several repos is one
     listing with several `sources`.
   - **Dates:** `posted_date` comes from the README. Month-day dates take their year from the README
     commit time, never from a repo name.
   - **Freshness:** `first_seen_at` is when this feed first saw the job. `last_seen_at` is the UTC
     day it was last confirmed upstream.
   - **Removal and retention:** a job missing from every healthy source gets
     `is_active_upstream: false`, meaning *no longer listed*, not *closed*. It is pruned 90 days
     after `last_seen_at`.
6. **Publish.** See the next section.

## The `latest-feed` release (v1 contract)

| Asset | Contents |
| --- | --- |
| `manifest.json` | `schema_version` `"1.0"`, `generated_at`, `content_hash`, counts, and every other asset's name, SHA-256 and record count |
| `sources.json` | Every discovered repo: classification, health, cadence, counts, `license_spdx`, `reuse_status` |
| `recent.json` | Active listings first seen in the last 7 days. First-sync baseline jobs count only if posted this week. |
| `jobs-NNN-<sha8>.json` | All retained listings (active plus 90-day archive), at most 1,000 per shard |
| `collector-state.json` | Private collector state (ETags, commit SHAs, snapshots). Not part of the feed. |

- **Order:**
  - Lists are sorted `first_seen_at` DESC, then `id` ASC.
  - Shards are numbered and filled from the oldest end, so new jobs only change the newest shard.
  - Reading shards in manifest order gives the global order.
- **Upload order:**
  1. New shards.
  2. `sources.json`, `recent.json` and the state.
  3. `manifest.json`, always **last**.
  4. Shards the new manifest no longer names, deleted only after that.

  GitHub can't overwrite an asset in place, so fixed-name files are uploaded as `<name>.next`, then
  the old asset is deleted and the new one renamed. If a reader hits that moment and gets a 404, it
  should retry after a few seconds.
- **No-op:** if `content_hash` matches the previous manifest, nothing is uploaded (`--force`
  overrides this).

## Schedule and cost

- `.github/workflows/sync-feed.yml` runs at **:17 past every hour (UTC)** on `ubuntu-slim`, with a
  15-minute timeout. One run at a time (`concurrency: job-feed-sync`).
- After publishing, it rebuilds the board and deploys it to GitHub Pages. It deploys only when the
  feed changed, or on a manual run.
- **The schedule is best-effort.** GitHub delays scheduled runs under load and sometimes drops them,
  which is why the manifest says `scheduled hourly (best-effort)` and `stale_after_hours: 3`.
- **Manual runs:** *Actions → Sync job feed → Run workflow*, with optional `refresh_catalog` and
  `force_publish`.
- **The 60-day rule:** GitHub turns off scheduled workflows in public repos after 60 days without
  repository activity. The hourly runs don't commit anything, so they don't count as activity. If
  the board stops updating, open *Actions → Sync job feed*, click *Enable workflow*, then *Run
  workflow*. A commit every few weeks also keeps it on.
- **$0 budget:** Actions minutes are free for public repositories, and so are GitHub Pages, release
  storage and downloads. Keep the Actions spending limit at $0 under *Settings → Billing* as a
  safety net.

## Reading the feed from Customize-Resume

1. The release is public, so no token is strictly needed. To get a higher API rate limit, use a
   **fine-grained personal access token** with **Contents: read-only** and nothing else, stored as
   `FEED_GITHUB_TOKEN` in Customize-Resume's `.env` (never committed).
2. Fetch `GET /repos/sanketmuchhala/jobboard/releases/tags/latest-feed`, then download
   `manifest.json` (asset API, `Accept: application/octet-stream`).
3. Download the files the manifest names and check each SHA-256. Skip files you already have, since
   shard names are content-addressed. If the manifest is younger than `stale_after_hours`, the feed
   is current.

`job-feed pull --out-dir <dir>` does all of this with `GITHUB_TOKEN=$FEED_GITHUB_TOKEN`.

## Development

```bash
uv run pytest          # fully offline: sockets are blocked, GitHub is faked with httpx.MockTransport
uv run ruff check
```

Layout: `src/job_feed/`
- `adapters/` holds the `FeedSourceAdapter` protocol and the jobright GitHub adapter. Other sources
  plug in here.
- `parsers/` reads the README tables.
- `normalize.py`, `merge.py` and `sync.py` handle identity, freshness and the sync pass.
- `publisher.py` builds the bundle and uploads the release; `validate.py` checks it before publishing.
- `site.py`, `web/` and `serve.py` are the job board.
- Tests use synthetic READMEs in `tests/fixtures/`.
