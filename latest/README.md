# jobsboard.dev weekly snapshot

Snapshot: **2026-12-21T01:08:55Z** · 14,193 active CS/technology jobs · license **CC-BY-4.0**
(attribution: jobsboard.dev (https://jobsboard.dev), from employers' public ATS job boards).

| File | |
|---|---|
| `jobs.csv.gz` | gzip CSV, one row per job |
| `jobs.parquet` | Parquet (zstd), same columns |
| `stats.json` | the numbers behind https://jobsboard.dev/stats/ |

Every `apply_url` is the employer's own ATS page. No job descriptions and no personal data are included.
days_open and repost_count_90d reflect public ATS snapshot observations only, not employer hiring intent.

## Query it in the browser (DuckDB-WASM, no download)

```sql
SELECT category, count(*) AS n FROM 'https://raw.githubusercontent.com/sanketmuchhala/jobboard/snapshots/latest/jobs.parquet' GROUP BY 1 ORDER BY n DESC;
```

Paste into https://shell.duckdb.org/ — raw.githubusercontent.com serves these files with open CORS.

## Columns

- `canonical_id` (string)
- `lineage_id` (string)
- `company` (string)
- `company_slug` (string)
- `title` (string)
- `ats_provider` (string)
- `apply_url` (string)
- `location` (string)
- `country` (string)
- `work_model` (string)
- `seniority` (string)
- `category` (string)
- `sector` (string)
- `comp_min` (float)
- `comp_max` (float)
- `comp_currency` (string)
- `comp_period` (string)
- `comp_min_usd` (int)
- `comp_max_usd` (int)
- `comp_source` (string)
- `visa_sponsorship` (bool)
- `stack_tags` (string)
- `ai_coding_tools` (string)
- `first_seen_at` (string)
- `last_verified_at` (string)
- `days_open` (int)
- `repost_count_90d` (int)
- `staleness_tier` (string)
