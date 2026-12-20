"""Open-data snapshot: flat rows from the public record, deterministic gzip CSV, README with the DuckDB query."""
import csv
import gzip
import importlib.util
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("export_snapshot", ROOT / "scripts" / "export_snapshot.py")
es = importlib.util.module_from_spec(spec)
sys.modules["export_snapshot"] = es
spec.loader.exec_module(es)


def seeded(tmp_path):
    from db import store
    from ingest.dedupe import dedupe
    from ingest.normalize import normalize
    path = tmp_path / "main.db"
    db = store.connect(f"sqlite:///{path}")
    raw = {"external_id": "1", "title": "Backend Engineer", "company": "Acme", "location": "New York, NY",
           "description": "Python and Postgres. Salary: $150,000 - $180,000.", "posted_at": "2026-12-30T00:00:00Z",
           "apply_url": "https://jobs.lever.co/acme/1", "structured": {}}
    store.upsert_groups(db, dedupe([normalize(raw, ats="lever", company_slug="acme",
                                              fetched_at="2027-01-01T00:00:00Z")]), "2027-01-01T00:00:00Z")
    db.close()
    return f"sqlite:///{path}"


def test_flatten_covers_every_column():
    rec = {"canonical_id": "x", "stack_tags": ["python", "go"], "ai_coding_tools": [],
           "compensation": {"min": 1.0, "max": 2.0, "currency": "USD", "period": "year", "min_usd": 1,
                            "max_usd": 2, "source": "ats"},
           "liveness": {"days_open": 3, "staleness_tier": "fresh"}}
    row = es.flatten(rec)
    assert set(row) == {c for c, _ in es.COLUMNS}
    assert row["stack_tags"] == "python;go" and row["comp_source"] == "ats" and row["days_open"] == 3


def test_export_writes_csv_readme_and_is_deterministic(tmp_path):
    url = seeded(tmp_path)
    from datetime import UTC, datetime
    now = datetime(2027, 1, 3, 2, 0, tzinfo=UTC)
    meta = es.export(url, tmp_path / "a", now)
    es.export(url, tmp_path / "b", now)
    assert meta["rows"] == 1 and meta["license"] == "CC-BY-4.0"
    assert (tmp_path / "a" / "jobs.csv.gz").read_bytes() == (tmp_path / "b" / "jobs.csv.gz").read_bytes()
    rows = list(csv.DictReader(io.StringIO(gzip.decompress((tmp_path / "a" / "jobs.csv.gz").read_bytes()).decode())))
    assert rows[0]["apply_url"] == "https://jobs.lever.co/acme/1" and rows[0]["company_slug"] == "acme"
    assert "description" not in rows[0]
    readme = (tmp_path / "a" / "README.md").read_text()
    assert "snapshots/latest/jobs.parquet" in readme and "CC-BY-4.0" in readme
