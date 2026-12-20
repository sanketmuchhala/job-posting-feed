# CS careers platform: final report

Repository `sanketmuchhala/jobboard`. Baseline `59615d9`, final `3b804f3` plus this report.
Live at **https://jobsboard.dev/**. `sanketmuchhala.com/jobboard/` now 301-redirects there; that
domain change was made outside this work. Every number below comes from a command that was run;
nothing is estimated.

## 1. Executive summary

**Implemented**
- CS taxonomy v1.0 and a deterministic title classifier with seniority.
- Review CLI with durable overrides.
- Live company verification: 20 boards became 62, every one verified through documented endpoints.
- Additive migrations: enrichment for location, work mode, salary and visa; full-text search;
  a covering index.
- A batched, resumable backfill.
- A read-only `/api/jobs` with validated parameters, full-text search and disjunctive facets
  (also at `/jobboard/api/jobs`).
- A new sidebar filter UI driven by URL state, deployed live, with a labelled client-side fallback.
- Regression gates.
- A rewritten README.

Every phase was committed and pushed. CI runs ruff, pytest and the jsdom tests on each run.

**Outstanding**
- The user-provided 50-title fixture is missing, so AC-01 is unverified. On a blind holdout the
  exact accuracy is 73%, which would miss the 90% bar.
- The API has no public host yet (your roadmap proposes Railway); the live site uses the
  client-side fallback.
- No replacement slugs were searched for the 8 invalid candidates.
- Two candidates need review.

## 2. Files changed

Created:

| File | Purpose |
|---|---|
| `config/taxonomy.yml`, `ingest/taxonomy.py` | taxonomy data and loader with integrity checks |
| `ingest/classify.py` | title normalization and classification; confidence heuristic; threshold 0.75 |
| `ingest/enrich/{__init__,seniority,location,work_mode,salary,visa}.py` | enrichment |
| `ingest/evaluate.py` | benchmark evaluator; abstentions count as wrong |
| `ingest/verify_companies.py`, `config/company_candidates.yml`, `reports/company_verification.{json,md}` | live company verification and its report |
| `ingest/backfill.py` | batched, resumable, idempotent classify/enrich backfill |
| `db/classification.py`, `db/enrichment.py` | write classification and enrichment; overrides; review queries |
| `db/migrate.py` | explicit migrations (`--check`) |
| `db/migrations/0002_classification.sql` … `0005_api_indexes.sql` (0004 per dialect) | additive schema |
| `review.py` | review CLI |
| `api/{__init__,params,query,app,server}.py` | read-only WSGI API |
| `web/config.js`, `web/assets/js/{state,api,render,app,static-source,main}.js` | the new board (ES modules) |
| `web/tests/*.mjs`, `package.json`, `package-lock.json` | jsdom tests (dev-only dependency) |
| `tests/test_{classify,seniority,review,verify_companies,enrich,api,regression}.py` | new Python tests |
| `tests/fixtures/{benchmark_proposed,holdout1_titles,holdout2_titles}.yml` | benchmark and holdouts, labelled by the assistant |
| `reports/cs_platform_report.md` | this report |

Modified:

| File | Change |
|---|---|
| `db/store.py` | per-dialect migrations; classify and enrich on upsert, kept on error; earliest `posted_at` kept; `pending_migrations` |
| `ingest/{greenhouse,lever,ashby}.py`, `ingest/normalize.py` | pass structured pay, location and workplace fields through |
| `ingest/http.py` | pacing and backoff jitter; explicit timeouts |
| `ingest/url_validator.py` | rejects lookalike hosts and embedded redirect targets (stricter only) |
| `ingest/run.py` | no mass-close on empty or suspect boards (3-run confirmation) |
| `ingest/export.py` | CS columns appended; legacy columns unchanged; `web/tests` not published |
| `config/companies.yml` | 42 verified additions; none removed |
| `web/index.html`, `web/assets/styles.css`, `web/import.html` (text) | sidebar and drawer layout |
| `.github/workflows/jobboard.yml` | backfill step; Node and jsdom tests |
| `Makefile`, `docker-compose.yml`, `.gitignore`, `README.md` | targets, `api` service, docs |
| `tests/{fakes,test_config,test_workers,test_postgres,test_expiry,test_ingest}.py` | updated for the above |

Removed: `web/assets/board.js` (replaced by `assets/js/`; still in git history).

You wrote `web/import.html` and `web/assets/import.js` (1106d18); I changed only one line of
import-page text.

## 3. Architecture

```text
ATS APIs (Greenhouse, Lever, Ashby; robots.txt, 2 req/s/host + jitter, 429 backoff)
  -> worker -> normalize (keeps structured fields) -> URL gate (quarantine on fail)
  -> dedupe -> upsert -> classify (rules or override) + enrich -> jobs, job_locations
  -> close guard -> nightly expiry (404/410)
  -> backfill (stale or pending only)
  -> export data/jobs.json (static fallback)    -> GitHub Pages board
  -> /api/jobs (FTS5 / tsvector, facets, re-checks the URL gate) -> board when API_BASE is set
```

A classification or enrichment failure never drops a job: it stays `pending`, or keeps a NULL
`enrich_version`, and the backfill retries it.

## 4. Taxonomy results

- Taxonomy: 10 categories, 197 subcategories, 535 aliases, 7 weak aliases, 2 patterns and 103
  non-CS phrases.
- Proposed benchmark (assistant-labelled before the classifier existed, then used during
  development): 50/50 category, 50/50 exact. That is a regression gate, **not** an accuracy claim.
- Blind holdout 2 (60 random live titles, labelled blind):
  - 45/60 category (75%), 44/60 exact (73%), coverage 75%, 0 non-CS false positives;
  - all 23 titles it classified got the right category; 15 were uncategorized and 22 non_cs.
- Live pool (15,156 jobs): 6,224 classified (41%), 5,134 non_cs (34%), 3,798 uncategorized (25%)
  waiting in the review queue.

The 16 remaining holdout errors:

- 15 are abstentions (uncategorized), for example:
  - "Senior Engineer, Backend, Bill Pay"
  - "Machine Learning Intern 2027 (Zurich)"
  - "Data Center Operations Engineer"
  - "Senior Staff Engineer, Big Data Infrastructure"
  - "Director, Field Engineering"
  - "Operating Systems Engineer | Consumer Devices" (0.70, below the threshold)
  - "Agent Post-Training, Computer Use Research"
  - 7 non-CS titles with no matching phrase
- 1 has the right category but the wrong specialty: "Security Engineer, Agent Security" was
  labelled ai-security-engineer and classified as security-engineer.

## 5. Company verification

Command: `uv run python -m ingest.verify_companies` (129 polite requests to public documented
endpoints). "HTTP 2xx" means every request on the adapter's fetch path succeeded; workers raise on
anything else. "Direct URLs" counts jobs whose apply link passed the gate. Identity is either the
Greenhouse board name confirmed by `/v1/boards/{slug}`, or a plausible slug for Lever and Ashby.

Run: 2026-12-20T01:51:46Z (live, public documented endpoints). Counts: {"verified": 62, "invalid": 8, "needs_review": 2}

| Company | ATS | Slug | HTTP | Active jobs | Direct URLs | CS jobs | Identity | Status | Origin |
|---|---|---|---|---:|---:|---:|---|---|---|
| Cohere | ashby | `cohere` | 2xx | 135 | 135 | 64 | slug_plausible | verified | candidate |
| ElevenLabs | ashby | `elevenlabs` | 2xx | 87 | 87 | 29 | slug_plausible | verified | candidate |
| Harvey | ashby | `harvey` | 2xx | 317 | 317 | 89 | slug_plausible | verified | candidate |
| Linear | ashby | `linear` | 2xx | 32 | 32 | 8 | slug_plausible | verified | current |
| Modal | ashby | `modal` | 2xx | 70 | 70 | 30 | slug_plausible | verified | candidate |
| Notion | ashby | `notion` | 2xx | 172 | 172 | 38 | slug_plausible | verified | current |
| OpenAI | ashby | `openai` | 2xx | 906 | 906 | 457 | slug_plausible | verified | current |
| Perplexity | ashby | `perplexity` | 2xx | 152 | 152 | 79 | slug_plausible | verified | candidate |
| PostHog | ashby | `posthog` | 2xx | 6 | 6 | 3 | slug_plausible | verified | candidate |
| Ramp | ashby | `ramp` | 2xx | 183 | 183 | 40 | slug_plausible | verified | current |
| Replit | ashby | `replit` | 2xx | 33 | 33 | 19 | slug_plausible | verified | candidate |
| Sierra | ashby | `sierra` | 2xx | 192 | 192 | 85 | slug_plausible | verified | candidate |
| Supabase | ashby | `supabase` | 2xx | 83 | 83 | 57 | slug_plausible | verified | candidate |
| Vanta | ashby | `vanta` | 2xx | 37 | 37 | 7 | slug_plausible | verified | candidate |
| Affirm | greenhouse | `affirm` | 2xx | 218 | 218 | 145 | confirmed | verified | candidate |
| Airbnb | greenhouse | `airbnb` | 2xx | 189 | 189 | 53 | confirmed | verified | current |
| Anduril Industries | greenhouse | `andurilindustries` | 2xx | 2644 | 2644 | 825 | confirmed | verified | candidate |
| Anthropic | greenhouse | `anthropic` | 2xx | 727 | 727 | 308 | confirmed | verified | candidate |
| Asana | greenhouse | `asana` | 2xx | 116 | 116 | 52 | confirmed | verified | candidate |
| Brex | greenhouse | `brex` | 2xx | 283 | 283 | 77 | confirmed | verified | candidate |
| Carta | greenhouse | `carta` | 2xx | 62 | 62 | 6 | confirmed | verified | candidate |
| Chime | greenhouse | `chime` | 2xx | 76 | 76 | 34 | confirmed | verified | candidate |
| Cloudflare | greenhouse | `cloudflare` | 2xx | 561 | 561 | 225 | confirmed | verified | current |
| Cockroach Labs | greenhouse | `cockroachlabs` | 2xx | 7 | 7 | 2 | confirmed | verified | candidate |
| Coinbase | greenhouse | `coinbase` | 2xx | 221 | 221 | 111 | confirmed | verified | current |
| Databricks | greenhouse | `databricks` | 2xx | 745 | 745 | 481 | confirmed | verified | current |
| Datadog | greenhouse | `datadog` | 2xx | 392 | 392 | 122 | confirmed | verified | candidate |
| Discord | greenhouse | `discord` | 2xx | 23 | 23 | 10 | confirmed | verified | candidate |
| Dropbox | greenhouse | `dropbox` | 2xx | 78 | 78 | 43 | confirmed | verified | candidate |
| Duolingo | greenhouse | `duolingo` | 2xx | 61 | 61 | 27 | confirmed | verified | candidate |
| Elastic | greenhouse | `elastic` | 2xx | 324 | 324 | 163 | confirmed | verified | candidate |
| Faire | greenhouse | `faire` | 2xx | 69 | 69 | 24 | confirmed | verified | candidate |
| Figma | greenhouse | `figma` | 2xx | 152 | 152 | 43 | confirmed | verified | current |
| Fivetran | greenhouse | `fivetran` | 2xx | 168 | 168 | 65 | confirmed | verified | candidate |
| Flexport | greenhouse | `flexport` | 2xx | 226 | 226 | 26 | confirmed | verified | candidate |
| GitLab | greenhouse | `gitlab` | 2xx | 228 | 228 | 105 | confirmed | verified | current |
| Grafana Labs | greenhouse | `grafanalabs` | 2xx | 104 | 104 | 53 | confirmed | verified | candidate |
| Gusto | greenhouse | `gusto` | 2xx | 82 | 82 | 25 | confirmed | verified | candidate |
| Instacart | greenhouse | `instacart` | 2xx | 82 | 82 | 35 | confirmed | verified | current |
| MongoDB | greenhouse | `mongodb` | 2xx | 455 | 455 | 188 | confirmed | verified | candidate |
| Nextdoor | greenhouse | `nextdoor` | 2xx | 27 | 27 | 11 | confirmed | verified | candidate |
| Nuro | greenhouse | `nuro` | 2xx | 92 | 92 | 61 | confirmed | verified | candidate |
| Okta | greenhouse | `okta` | 2xx | 331 | 331 | 182 | confirmed | verified | candidate |
| Oscar Health | greenhouse | `oscar` | 2xx | 166 | 166 | 43 | confirmed | verified | current |
| Peloton | greenhouse | `peloton` | 2xx | 50 | 50 | 13 | confirmed | verified | current |
| Pinterest | greenhouse | `pinterest` | 2xx | 129 | 129 | 73 | confirmed | verified | current |
| Reddit | greenhouse | `reddit` | 2xx | 175 | 175 | 91 | confirmed | verified | current |
| Robinhood | greenhouse | `robinhood` | 2xx | 215 | 215 | 99 | confirmed | verified | current |
| Roblox | greenhouse | `roblox` | 2xx | 257 | 257 | 187 | confirmed | verified | candidate |
| Rubrik | greenhouse | `rubrik` | 2xx | 240 | 240 | 81 | confirmed | verified | candidate |
| Samsara | greenhouse | `samsara` | 2xx | 312 | 312 | 89 | confirmed | verified | candidate |
| Scale AI | greenhouse | `scaleai` | 2xx | 152 | 152 | 76 | confirmed | verified | candidate |
| SoFi | greenhouse | `sofi` | 2xx | 67 | 67 | 20 | confirmed | verified | candidate |
| Stripe | greenhouse | `stripe` | 2xx | 741 | 741 | 247 | confirmed | verified | current |
| Toast | greenhouse | `toast` | 2xx | 306 | 306 | 71 | confirmed | verified | candidate |
| Twilio | greenhouse | `twilio` | 2xx | 103 | 103 | 51 | confirmed | verified | candidate |
| Twitch | greenhouse | `twitch` | 2xx | 46 | 46 | 24 | confirmed | verified | candidate |
| Vercel | greenhouse | `vercel` | 2xx | 82 | 82 | 40 | confirmed | verified | candidate |
| Waymo | greenhouse | `waymo` | 2xx | 312 | 312 | 148 | confirmed | verified | candidate |
| Match Group | lever | `matchgroup` | 2xx | 69 | 69 | 33 | slug_plausible | verified | current |
| Palantir | lever | `palantir` | 2xx | 315 | 315 | 195 | slug_plausible | verified | current |
| Zoox | lever | `zoox` | 2xx | 272 | 272 | 136 | slug_plausible | verified | current |
| Airtable | greenhouse | `airtable` | 2xx | 11 | 11 | 0 | confirmed | needs_review; no CS-classified jobs | candidate |
| Calendly | greenhouse | `calendly` | 2xx | 2 | 2 | 0 | confirmed | needs_review; no CS-classified jobs | candidate |
| Cursor | ashby | `cursor` | not_found | 0 | 0 | 0 | unchecked | invalid; ashby board 'cursor' not found | candidate |
| Benchling | greenhouse | `benchling` | not_found | 0 | 0 | 0 | unchecked | invalid; greenhouse board 'benchling' not found | candidate |
| dbt Labs | greenhouse | `dbtlabsinc` | not_found | 0 | 0 | 0 | unchecked | invalid; greenhouse board 'dbtlabsinc' not found | candidate |
| Gemini | greenhouse | `gemini` | 2xx | 5 | 0 | 0 | confirmed | invalid; adapter parsed no jobs | candidate |
| Pure Storage | greenhouse | `purestorage` | 2xx | 468 | 468 | 148 | mismatch | invalid; board name 'Everpure' does not match 'Pure Storage' | candidate |
| Plaid | lever | `plaid` | not_found | 0 | 0 | 0 | unchecked | invalid; lever site 'plaid' not found | candidate |
| Shield AI | lever | `shieldai` | 2xx | 0 | 0 | 0 | slug_plausible | invalid; no listed jobs | candidate |
| Spotify | lever | `spotify` | 2xx | 0 | 0 | 0 | slug_plausible | invalid; no listed jobs | candidate |

Not added (no `companies.yml` entry was removed or replaced):
- **Pure Storage**: its board name is "Everpure". It's verified as a board, but it's held for your
  decision.
- **Airtable, Calendly**: no CS-classified jobs.
- **Gemini**: embed URLs fail the gate.
- **Benchling, dbtlabsinc, Plaid, Cursor**: the board was not found.
- **Spotify, Shield AI**: Lever answered, but listed 0 jobs.

## 6. Database changes

- **0002_classification**: classification columns, the `classification_overrides` table, indexes.
- **0003_enrich**: `source_meta`, location, work mode, salary and visa columns, `enrich_version`
  and the `job_locations` table, with indexes.
- **0004_fts**: on SQLite, an FTS5 external-content table plus triggers; on Postgres, a generated
  weighted `search_tsv` column plus a GIN index.
- **0005_api_indexes**: a covering index plus `ANALYZE`. On 15,156 rows it cut a search-and-facets
  request from 3.3 s to 0.07 s; EXPLAIN shows `SEARCH j USING COVERING INDEX jobs_api_cover`.
- Run `make migrate`. The API never migrates; it answers 503 until the schema is migrated.
- Backfill: `python -m ingest.backfill [--dry-run] [--batch N] [--resume-after ID] [--only classify|enrich] [--rebuild-fts]`.
  It is keyset-batched, never touches overrides, and is idempotent.
  - On a copy of the live database: 15,157 rows before and after, an identical hash of
    `(id, apply_url)`, and a second run processed 0.
  - Enrichment 1.1 re-run over 15,156 jobs: 22 s, with job and location counts unchanged
    (15,156 and 20,487).

## 7. API and frontend

The brief's example requests, verbatim, against the local API on the 15,156-job database
(`python -m api.server`):

| Request | HTTP | Total | Time |
|---|---|---:|---:|
| `/api/jobs?category=ai&remote=true&posted_within=7d` | 200 | 11 | 0.59 s (first request: schema check) |
| `/api/jobs?category=cybersecurity&posted_within=24h` | 200 | 0 (none posted in the last 24 h) | 2 ms |
| `/api/jobs?category=data&subcategory=data-scientist&seniority=new-grad` | 200 | 2 | 8 ms |
| `/api/jobs?category=software-engineering&country=US&visa_sponsorship=yes` | 200 | 0 (only 24 jobs say "yes" at all) | 17 ms |
| `/api/jobs?q=python&work_mode=hybrid&city=New%20York` | 200 | 53 | 158 ms |
| `/api/jobs?salary_min=120000&currency=USD&salary_period=annual` | 200 | 1,943 | 121 ms |

All six had `withheld` = 0. Invalid input returns 400 with every problem listed, for example:
- `foo=1`
- `page_size=1000`
- `country=USA`
- salary sorts without a currency
- `salary_min` greater than `salary_max`

FTS syntax and SQL text in `q` are inert (tested).

**Frontend**
- Sidebar on desktop and drawer on mobile, all with counts:
  category, dependent specialty, seniority, work mode, posted, country, city, salary (range plus
  currency and period), visa, company (searchable) and job board.
- Status selector; chips; Clear all; Retry on error; slider pager.
- Filter clicks `pushState`, search `replaceState`s, and popstate restores the view. A sequence
  guard plus AbortController stops stale responses from overwriting newer ones.
- Built with `textContent` only, and only https apply links are rendered.
- Old links (`?type=internship`) and the brief's spellings are translated.

The static fallback is labelled on the page. Over 8 queries on the live export it matched the API
exactly: every total and all 72 facet groups. Its text search covers title, company and location
only.

Shareable examples:
- https://jobsboard.dev/?category=ai&work_mode=remote&posted_within=7
- https://jobsboard.dev/?category=data&city=New+York
- https://jobsboard.dev/?status=all&salary_currency=USD&salary_period=year&salary_min=150000&salary_max=200000&sort=salary_desc

## 8. Test results

| Command | Baseline (59615d9) | Final |
|---|---|---|
| `uv run ruff check .` | clean | clean |
| `uv run pytest` | 68 passed, 1 skipped | **373 passed, 2 skipped** (skipped: Postgres-only) |
| `TEST_POSTGRES_URL=… uv run pytest` (throwaway Postgres 16) | – | **375 passed, 0 skipped** |
| `npm test` (node:test + jsdom) | – | **33 passed, 0 failed** |
| CI run 50573367600 (push of 3b804f3) | – | success: 62 boards ok, 0 failed, 0 quarantined, 70 requests, held open none; expiry checked 800 (770 alive, 3 expired, 27 unknown); 15,153 exported |

Two failures happened along the way. Commit `994e8ad` was pushed with one failing test (fixed in
`36843d2`). The first P6 CI run failed on Node 22 differences: the test glob, ICU number
formatting, and jsdom history timing; all were fixed before anything deployed.

Performance:
- ingest: 62 boards in about 61 s with 70 requests;
- backfill: 15,156 jobs in 22–38 s;
- API: 2–200 ms per request;
- static fallback: 1–6 ms per filter change.

## 9. Acceptance checklist

| AC | Result | Evidence |
|---|---|---|
| AC-01 | **UNVERIFIED** | The user fixture is missing. The proposed benchmark scores 50/50, but it was seen during development. On the blind holdout exact accuracy is 44/60 = 73%, which would **fail** the 90% bar. |
| AC-02 | PASS | Below 0.75 a job becomes `uncategorized` and is kept; `review.py queue`; 3,798 live jobs in the queue; tests in `test_review.py` |
| AC-03 | PASS | `test_override_survives_reingest`, plus the reclassify and backfill tests in `test_review.py` |
| AC-04 | PASS (with a note) | 42 new and 20 existing boards = 62 verified live via documented endpoints, each with active CS jobs. Only 3 ATS providers are used (SmartRecruiters is off: robots.txt), not 4 |
| AC-05 | **FAIL** (partial) | 8 invalid candidates were rejected and none added (tested). They were **not** replaced with alternative slugs: the 42 additions came from other candidates, and Pure Storage ("Everpure") awaits a decision |
| AC-06 | PASS (locally) | The verbatim URL returns 11 jobs on the live copy, all with direct URLs; `test_api_ai_remote_7d` and the brief-URL tests check semantics and the gate. Not publicly hosted |
| AC-07 | PASS | Every parameter in the brief's list is implemented and tested on its own and in combination (`test_api.py`, `test_regression.py`), on SQLite and Postgres |
| AC-08 | PASS | FTS5 / tsvector over title, company and description; title matches rank first (test) |
| AC-09 | PASS | jsdom tests: counts render, the URL updates with no reload. Live board deployed. A visual check in a real browser was not automated (UNVERIFIED visually) |
| AC-10 | PASS | URL round-trip tests; a shared URL renders the same state (jsdom) |
| AC-11 | PASS | jsdom: `history.back()` restores the checkboxes and results |
| AC-12 | PASS | `test_enrich.py`: unknown kept, ambiguous becomes conditional or unknown, no currency conversion, benefits and bonus rejected |
| AC-13 | PASS | Existing dedupe tests pass; re-ingest gives identical IDs and URLs (`test_regression.py`) |
| AC-14 | PASS | Expiry tests pass; CI expiry run expired 3 jobs on 404/410; empty-board and failed-board safety tests |
| AC-15 | PASS | Brief fixtures rejected at ingest (quarantined) and at the API (withheld): `test_regression.py` |
| AC-16 | PASS | Migration and backfill on a copy of the live database: same rows, same `(id, apply_url)` hash; `0001→0002` migration test |
| AC-17 | PASS | All pre-existing tests pass. One (`test_rerun_is_idempotent_and_closes_removed_jobs`) was updated on purpose to the new 3-run close rule, as stated in commit 9193c0f |
| AC-18 | PASS | 373/373 (375 with Postgres), 33/33 JS |
| AC-19 | PASS | Vanilla ES modules, no framework or build step; theme, fonts and the user's header and import page kept |
| AC-20 | PASS | README covers setup, verification, migrations, backfill, API, frontend, operations and tests; its commands were run |

## 10. Remaining actions

1. **Benchmark**: supply the real 50-title fixture, or approve the proposed labels. AC-01 can't
   pass until then, and the blind holdout says the classifier is likely below 90% exact. The
   biggest gap is abstentions.
2. **API host**: choose one (your roadmap proposes Railway). Then deploy `api.app:app` with a
   read-only database role, run `make migrate` with an admin credential, and set `API_BASE` in
   `web/config.js`.
3. **Companies**: decide on Pure Storage ("Everpure"). I can search for replacement slugs for the
   7 not-found or empty candidates (AC-05).
4. **Review queue**: 3,798 uncategorized live jobs, reviewable with `review.py`.
5. **Visual check**: the layout in a real browser (desktop and mobile) is not covered by automated
   tests.
