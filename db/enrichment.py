"""Write enrichment columns and job_locations for stored jobs (see ingest.enrich)."""

from __future__ import annotations

import json

from db.store import DB
from ingest.enrich import ENRICH_VERSION, enrich

COLUMNS = ("city", "region", "country", "remote_scope", "work_mode", "work_mode_evidence", "salary_min",
           "salary_max", "salary_currency", "salary_period", "salary_text", "salary_source", "visa_sponsorship",
           "visa_evidence", "stack_tags", "ai_coding_tools", "enrich_version")


def compute(row: tuple) -> dict:
    title, location, description, source_meta = row
    try:
        structured = json.loads(source_meta or "{}")
    except ValueError:
        structured = {}
    return enrich(title or "", location or "", description or "", structured if isinstance(structured, dict) else {})


def apply(db: DB, jid: str, now: str) -> dict:
    rows = db.query("SELECT title, location, description, source_meta FROM jobs WHERE id = ?", (jid,))
    if not rows:
        raise LookupError(jid)
    e = compute(rows[0])
    sets = ", ".join(f"{c} = ?" for c in COLUMNS)
    db.execute(f"UPDATE jobs SET {sets}, enriched_at = ? WHERE id = ?", (*(e[c] for c in COLUMNS), now, jid))
    db.execute("DELETE FROM job_locations WHERE job_id = ?", (jid,))
    for loc in e["locations"]:
        db.execute(
            "INSERT INTO job_locations (job_id, position, raw, city, region, country, remote) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (jid, loc["position"], loc["raw"], loc["city"], loc["region"], loc["country"], loc["remote"]),
        )
    return e


def stale_batch(db: DB, after: str, batch: int) -> list[str]:
    rows = db.query(
        "SELECT id FROM jobs WHERE id > ? AND (enrich_version IS NULL OR enrich_version <> ?) ORDER BY id LIMIT ?",
        (after, ENRICH_VERSION, batch),
    )
    return [r[0] for r in rows]
