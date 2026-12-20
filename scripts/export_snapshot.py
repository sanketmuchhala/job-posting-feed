"""Weekly open-data snapshot: jobs.csv.gz (stdlib) and jobs.parquet (pyarrow, when available) plus a README.

    uv run --with pyarrow python scripts/export_snapshot.py --database-url sqlite:///data/main.db --out out/latest

One flat row per active CS/technology job, built from the same public record as /v1/jobs.json (no job
descriptions, no personal data). Licensed CC-BY-4.0. The weekly workflow pushes the output to the orphan
`snapshots` branch, so https://raw.githubusercontent.com/sanketmuchhala/jobboard/snapshots/latest/jobs.parquet
is served with open CORS and can be queried from DuckDB-WASM in a browser.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest.lineage import OBSERVATIONAL_NOTE, parse_ts, stamp  # noqa: E402

REPO = "sanketmuchhala/jobboard"
RAW = f"https://raw.githubusercontent.com/{REPO}/snapshots/latest"
LICENSE = "CC-BY-4.0"
ATTRIBUTION = "jobsboard.dev (https://jobsboard.dev), from employers' public ATS job boards"

# (column, type) — type is used for the Parquet schema; CSV writes text.
COLUMNS = [
    ("canonical_id", "string"), ("lineage_id", "string"), ("company", "string"), ("company_slug", "string"),
    ("title", "string"), ("ats_provider", "string"), ("apply_url", "string"), ("location", "string"),
    ("country", "string"), ("work_model", "string"), ("seniority", "string"), ("category", "string"),
    ("sector", "string"), ("comp_min", "float"), ("comp_max", "float"), ("comp_currency", "string"),
    ("comp_period", "string"), ("comp_min_usd", "int"), ("comp_max_usd", "int"), ("comp_source", "string"),
    ("visa_sponsorship", "bool"), ("stack_tags", "string"), ("ai_coding_tools", "string"),
    ("first_seen_at", "string"), ("last_verified_at", "string"), ("days_open", "int"),
    ("repost_count_90d", "int"), ("staleness_tier", "string"),
]


def flatten(rec: dict) -> dict:
    comp = rec.get("compensation") or {}
    live = rec.get("liveness") or {}
    return {
        **{k: rec.get(k) for k in ("canonical_id", "lineage_id", "company", "company_slug", "title", "ats_provider",
                                   "apply_url", "location", "country", "work_model", "seniority", "category",
                                   "sector", "visa_sponsorship")},
        "comp_min": comp.get("min"), "comp_max": comp.get("max"), "comp_currency": comp.get("currency"),
        "comp_period": comp.get("period"), "comp_min_usd": comp.get("min_usd"), "comp_max_usd": comp.get("max_usd"),
        "comp_source": comp.get("source"),
        "stack_tags": ";".join(rec.get("stack_tags") or []),
        "ai_coding_tools": ";".join(rec.get("ai_coding_tools") or []),
        **{k: live.get(k) for k in ("first_seen_at", "last_verified_at", "days_open", "repost_count_90d",
                                    "staleness_tier")},
    }


def records(db_url: str, now: datetime) -> list[dict]:
    from db import store
    from ingest.artifacts import load_rows, sectors
    from ingest.public import record
    db = store.DB(db_url)
    try:
        active, _ = load_rows(db)
    finally:
        db.close()
    sector_of = sectors()
    recs = [record(j, now, sector_of.get(j["company_slug"].lower(), "other")) for j in active]
    return sorted((flatten(r) for r in recs), key=lambda r: r["canonical_id"])


def write_csv_gz(rows: list[dict], path: Path) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=[c for c, _ in COLUMNS], lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if v is None else v) for k, v in r.items()})
    # mtime=0: identical rows give identical bytes, so an unchanged week makes no diff
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
        g.write(buf.getvalue().encode())


def write_parquet(rows: list[dict], path: Path, meta: dict) -> bool:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        print("note: pyarrow not installed; jobs.parquet not written (the workflow runs with --with pyarrow)",
              file=sys.stderr)
        return False
    types = {"string": pa.string(), "float": pa.float64(), "int": pa.int64(), "bool": pa.bool_()}
    schema = pa.schema([(c, types[t]) for c, t in COLUMNS],
                       metadata={k.encode(): str(v).encode() for k, v in meta.items()})
    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(table, path, compression="zstd")
    return True


def readme(meta: dict, parquet: bool) -> str:
    q = f"SELECT category, count(*) AS n FROM '{RAW}/jobs.parquet' GROUP BY 1 ORDER BY n DESC"
    return f"""# jobsboard.dev weekly snapshot

Snapshot: **{meta['snapshot_ts']}** · {meta['rows']:,} active CS/technology jobs · license **{LICENSE}**
(attribution: {ATTRIBUTION}).

| File | |
|---|---|
| `jobs.csv.gz` | gzip CSV, one row per job |
| `jobs.parquet` | {'Parquet (zstd), same columns' if parquet else 'not in this snapshot'} |
| `stats.json` | the numbers behind https://jobsboard.dev/stats/ |

Every `apply_url` is the employer's own ATS page. No job descriptions and no personal data are included.
{OBSERVATIONAL_NOTE}

## Query it in the browser (DuckDB-WASM, no download)

```sql
{q};
```

Paste into https://shell.duckdb.org/ — raw.githubusercontent.com serves these files with open CORS.

## Columns

{chr(10).join(f'- `{c}` ({t})' for c, t in COLUMNS)}
"""


def export(db_url: str, out: Path, now: datetime) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows = records(db_url, now)
    meta = {"snapshot_ts": stamp(now), "rows": len(rows), "license": LICENSE, "attribution": ATTRIBUTION,
            "source": "https://jobsboard.dev", "observational_note": OBSERVATIONAL_NOTE}
    write_csv_gz(rows, out / "jobs.csv.gz")
    parquet = write_parquet(rows, out / "jobs.parquet", meta)
    (out / "README.md").write_text(readme(meta, parquet))
    (out / "meta.json").write_text(json.dumps({**meta, "parquet": parquet}, indent=2) + "\n")
    return {**meta, "parquet": parquet}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--now", help="ISO-8601 UTC time (default: now)")
    a = ap.parse_args(argv)
    now = parse_ts(a.now) if a.now else datetime.now(UTC).replace(microsecond=0)
    print(json.dumps(export(a.database_url, a.out, now)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
