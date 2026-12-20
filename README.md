# jobboard

**https://sanketmuchhala.com/jobboard/**

A job board where every Apply link goes straight to the employer. Jobs come from companies'
own public job boards, read through the documented APIs of their applicant tracking systems
(Greenhouse, Lever, Ashby). There are no aggregators, redirects, tracking links or sign-in walls
in between.

- **Validation gate.** Every `apply_url` must be on the employer's own domain, or on the
  canonical ATS page for that same company (for example `jobs.lever.co/{company}/...`).
  Aggregators, redirectors, shorteners, non-https links and another company's ATS page are
  quarantined and never published. See `ingest/url_validator.py`.
- **Polite and anonymous.** No auth, cookies, proxies or browsers. robots.txt is checked for
  every URL, requests are limited to 2 per second per host, and 429 responses get exponential
  backoff.
- **Fresh data only.** The database starts empty and fills only from the boards in
  `config/companies.yml`.
- Sources, terms and the reasons some sources are disabled are in [ATTRIBUTION.md](ATTRIBUTION.md).

## Layout

| Path | What |
|---|---|
| `ingest/` | one worker per ATS (`greenhouse.py`, `lever.py`, `ashby.py`, `smartrecruiters.py`), the shared `normalize.py`, the `url_validator.py` gate, `dedupe.py`, `roles.py` (title to role family), `run.py` (ingest) and `export.py` (board data) |
| `db/` | `store.py` (SQLite or Postgres) and `migrations/0001_init.sql` (fresh schema) |
| `refresh/expiry.py` | nightly check: re-GET each `apply_url`; 404 or 410 marks the job expired and drops it from the feed |
| `config/companies.yml` | the boards to ingest; curate freely |
| `web/` | the static board (HTML, CSS, JS) |
| `service.py`, `Dockerfile`, `docker-compose.yml` | long-running service with Postgres |
| `.github/workflows/jobboard.yml` | every 6 hours: test, ingest, nightly expiry check, export, deploy to GitHub Pages |

## Setup and run

Requires [uv](https://docs.astral.sh/uv/). Python 3.12 is installed by uv.

```sh
make setup            # uv sync
cp .env.example .env  # optional; defaults to SQLite at data/jobs.db
make ingest           # fetch every board in config/companies.yml into the database
make refresh          # expiry check (re-GET apply URLs)
make export           # write public/ (the board plus data/jobs.json and data/jobs.csv)
make serve            # export, then serve public/ at http://127.0.0.1:8787
```

Options: `python -m ingest.run --ats lever --company palantir`, and `python -m refresh.expiry --limit 500`.

### With Postgres (docker-compose)

```sh
cp .env.example .env   # set POSTGRES_PASSWORD
make up                # Postgres 16 + the service: ingest every 6 h, refresh nightly, export to ./public
```

Or point any command at an existing Postgres:
`DATABASE_URL=postgresql://user:pass@host:5432/jobs make ingest`.

## Data model

`jobs` holds one row per real-world job (after dedupe), with `apply_url NOT NULL` and
`CHECK (apply_url LIKE 'https://%')`. The common record is `{external_id, ats, company_slug,
title, company, location, description, apply_url, posted_at, fetched_at}`. Status is one of:

- `active`
- `closed`: gone from the employer's board
- `expired`: the apply URL returned 404 or 410

Only `active` jobs are exported. `job_postings` maps every ATS record to its job. `quarantine`
keeps rejected records and the reason. `ingest_log` records every board on every run, including
skipped sources.

Dedupe is exact on `(ats, external_id)`. Across ATSs it fuzzy-matches normalized title, company
and location, and keeps the employer-domain link when both exist.

## Tests

```sh
make test   # offline; every HTTP call goes through httpx.MockTransport, sockets are blocked
TEST_POSTGRES_URL=postgresql://localhost:5432/scratch uv run pytest tests/test_postgres.py
```

The suite plants aggregator, shortener and foreign-ATS URLs and asserts they are quarantined.
It also covers the normalizer, deduper, expiry checker, workers, robots.txt handling and 429 backoff.

## Adding a company or a source

- **Company:** add its board slug under its ATS in `config/companies.yml`. The slug is the path
  segment of its public board, for example `jobs.lever.co/palantir` gives `palantir`.
- **Source:** needs the owner's approval first, then a terms review in ATTRIBUTION.md, a worker in
  `ingest/` and an entry in `ingest/sources.py`.
