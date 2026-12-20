# Running jobsboard.dev for (almost) $0

All data, both scrapers' results, the history and the website live on free GitHub features of this
**public** repository, plus Cloudflare's free plan in front of the site. The one part that can cost money
is the Railway service (the live API plus the second scraper, set up like rtx-tracker); see "Railway" below.
Without Railway the board still works fully: GitHub collects, stores and publishes on its own. Limits below
were read from GitHub's docs on 2026-12-20; re-check them if GitHub changes its plans.

## Where everything lives

| What | Where | Size today | Free limit |
|---|---|---|---|
| GitHub scraper (hourly at :17, tier-sharded, ≤15 min each) | GitHub Actions, `ubuntu-slim` runner | ≤6 h/day | standard runners are "free and unlimited on public repositories" ([docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)) |
| Main database (open jobs + jobs closed in the last 30 days) | release `data`, asset `main-<stamp>.db.xz` | 12 MB packed (205 MB unpacked) | each file under 2 GiB, "no limit on the total size of a release, nor bandwidth usage", 1000 assets per release ([docs](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)) |
| Archive (jobs closed more than 30 days ago, old logs) | release `data`, asset `archive-<stamp>.db.xz` | empty until January 2027 | same |
| Backups | the last 8 main and 4 archive copies in the same release | ~100 MB | same |
| Run history (one row per run from either scraper) | `data/history/YYYY-MM-DD.csv`, committed to the repo | ~1 KB/day | repository recommended under 1 GB |
| Website and the saved snapshot (`data/jobs.json`, 6 MB) | GitHub Pages behind Cloudflare | ~7 MB | site under 1 GB, soft 100 GB/month bandwidth ([docs](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)) |
| Live API + Railway scraper (00/06/12/18 UTC) | Railway service `api` (`Dockerfile.api`) | one small container | **not free**: billed by Railway's plan and usage |

The board asks the live API first and falls back to the snapshot, which it filters in the browser
(`web/assets/js/static-source.js`) with the same filters and facets. Unset the `JOBBOARD_API_BASE`
repository variable and the board runs on the snapshot alone, with no server at all.

## How the data stays small

- **Main database = what the board needs.** `db/archive.py` runs after every collection and moves jobs
  that closed or expired more than 30 days ago (with their postings, locations and overrides) and log rows
  older than 30 days into the archive, in one atomic transaction. Open jobs always stay, however old: they
  are still on the employer's board, and archiving them would make the next run treat them as new.
- **The search index is not stored.** `db/pack.py` empties the full-text index (derived data, about a third
  of the file), VACUUMs and xz-compresses: 205 MB becomes 12 MB. Unpacking rebuilds the index in about a
  second.
- **Old copies are pruned** after each successful upload, keeping 8 main and 4 archive copies (two days).
  New copies are uploaded under new names *before* old ones are deleted, so a failed run never leaves the
  release without data.
- **Guards.** A run refuses to start without a stored database, and `db.pack --baseline` refuses to store a
  copy with under half the previous copy's jobs, so a broken run cannot replace good data.

## Rules that keep it free

1. **Keep the repository public.** On a private repository Actions minutes are billed (`ubuntu-slim` is
   listed at $0.002/min) and storage has small allowances.
2. **Use standard runners only** (`ubuntu-slim`, `ubuntu-latest`). Larger runners are billed even for
   public repositories.
3. **Stay inside 15 minutes per run.** `ubuntu-slim` jobs stop at 15 minutes. `INGEST_BUDGET_SECONDS`
   (360 s, or 180 s on the nightly expiry run) stops starting new boards in time; skipped boards come first
   on the next run.
4. **Never commit databases or exports to git.** Every commit would keep a full copy in the history forever,
   and the repository should stay under 1 GB. Data goes to the release; `data/` and `public/` are ignored.
5. **Keep the published site small.** The snapshot is ~6 MB for 17,000 jobs; Pages allows 1 GB.
   Cloudflare caches it, which keeps Pages bandwidth far below the soft 100 GB/month.
6. **Pages is for a free public site.** GitHub's terms do not allow Pages for an online business or SaaS.
   A free job board is fine; charging for it would need a different host.
7. **Don't add paid services or AI APIs.** Classification and enrichment are deterministic and run on the
   runner.

## Railway: the only paid part, kept small

- **One service, no database server.** The `api` service runs the API and the Railway scraper loop in
  one container (as rtx-tracker does). The API reads a local SQLite copy of the newest stored database,
  refreshed from the release every 10 minutes, so it needs no Postgres.
- **The Railway Postgres database is unused** since this change. Removing it is the biggest saving; the
  data is safe in the release. (Not removed automatically: deleting it is the owner's call.)
- **Bounded work.** Four collections a day with the same 6-minute ingest budget; between runs the
  container only answers API requests.
- **Watch the bill** in Railway's usage page; if it ever matters more than the extra scraper and the live
  API, unset `JOBBOARD_API_BASE` and stop the service. Nothing else depends on it.

## Things to watch

- **Inactive repository.** GitHub disables scheduled workflows in a public repository after 60 days with no
  repository activity. Every run commits its history row, which is repository activity, so this should not
  happen; if collection ever stops, re-enable "Collect jobs" in the Actions tab.
- **Rate limits.** Ten Workday companies answer GitHub's runner IPs with 429. Those boards fail for that run
  and keep their jobs open; they don't cost anything.
- **Growth.** At today's rate the archive gains roughly what closes each month. If the main copy ever nears
  2 GiB unpacked, lower `--days`; if the archive nears 2 GiB packed, start a new yearly archive asset.
