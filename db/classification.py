"""Store CS classifications on jobs, with manual overrides taking precedence.

The rules (ingest.classify) write jobs.category/subcategory/... with classification_source 'rules'.
A row in classification_overrides always wins: it is applied on every write, so re-ingest,
`reclassify`, `reclassify-all` and taxonomy upgrades never undo a reviewer's decision.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from db.store import DB
from ingest.classify import CLASSIFIED, NON_CS, classify
from ingest.taxonomy import Taxonomy, load


class ReviewError(ValueError):
    pass


def _override(db: DB, jid: str):
    rows = db.query("SELECT status, category, subcategory, note FROM classification_overrides WHERE job_id = ?", (jid,))
    return rows[0] if rows else None


def apply(db: DB, jid: str, title: str, now: str, tax: Taxonomy | None = None) -> str:
    """Classify one job (rules, then any override) and store the result. Returns the stored status."""
    tax = tax or load()
    r = classify(title, tax)
    evidence = {
        "matched_keywords": r.matched_keywords, "related": r.related, "reasons": r.reasons, "candidate": r.candidate,
    }
    status, cat, sub, conf, source = r.classification_status, r.category, r.subcategory, r.confidence, "rules"
    ov = _override(db, jid)
    if ov:
        status, cat, sub, note = ov
        conf, source = 1.0, "override"
        evidence["override_note"] = note
        evidence["rules_result"] = {"status": r.classification_status, "subcategory": r.subcategory,
                                    "confidence": r.confidence}
    db.execute(
        "UPDATE jobs SET category = ?, subcategory = ?, classification_confidence = ?, classification_status = ?, "
        "classification_source = ?, classification_version = ?, classification_evidence = ?, classified_at = ?, "
        "seniority = ? WHERE id = ?",
        (cat, sub, conf, status, source, tax.version, json.dumps(evidence, sort_keys=True), now, r.seniority, jid),
    )
    return status


def reclassify_batch(db: DB, now: str, after: str = "", batch: int = 500, stale_only: bool = False,
                     dry_run: bool = False, tax: Taxonomy | None = None) -> tuple[list[dict], str]:
    """Classify up to `batch` jobs with id > after (keyset order, so a run can resume from the last id).

    Returns (changes, last_id). With dry_run nothing is written; changes lists what would change.
    stale_only limits it to jobs never classified or classified by another taxonomy version.
    """
    tax = tax or load()
    where = "id > ?"
    params: list = [after]
    if stale_only:
        where += (" AND (classification_version IS NULL OR classification_version <> ?"
                  " OR classification_status = 'pending')")
        params.append(tax.version)
    rows = db.query(
        f"SELECT id, title, category, subcategory, classification_status FROM jobs WHERE {where} ORDER BY id LIMIT ?",
        (*params, batch),
    )
    changes = []
    for jid, title, cat, sub, status in rows:
        ov = _override(db, jid)
        if ov:
            new = (ov[0], ov[1], ov[2])
        else:
            r = classify(title, tax)
            new = (r.classification_status, r.category, r.subcategory)
        if new != (status, cat, sub):
            changes.append({"id": jid, "title": title, "from": [status, cat, sub], "to": list(new)})
        if not dry_run:
            apply(db, jid, title, now, tax)
    if not dry_run:
        db.commit()
    return changes, (rows[-1][0] if rows else "")


def _job(db: DB, jid: str):
    rows = db.query("SELECT id, title FROM jobs WHERE id = ?", (jid,))
    if not rows:
        raise ReviewError(f"no job {jid}")
    return rows[0]


def set_override(db: DB, jid: str, status: str, now: str, subcategory: str | None = None, note: str = "",
                 tax: Taxonomy | None = None) -> None:
    tax = tax or load()
    _, title = _job(db, jid)
    if status == CLASSIFIED:
        if subcategory not in tax.subcategories:
            raise ReviewError(f"unknown subcategory {subcategory!r}")
        category = tax.category_of(subcategory)
    elif status == NON_CS:
        category = subcategory = None
    else:
        raise ReviewError(f"override status must be {CLASSIFIED} or {NON_CS}")
    db.execute(
        "INSERT INTO classification_overrides (job_id, status, category, subcategory, note, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (job_id) DO UPDATE SET status = excluded.status, "
        "category = excluded.category, subcategory = excluded.subcategory, note = excluded.note, "
        "updated_at = excluded.updated_at",
        (jid, status, category, subcategory, note[:500], now, now),
    )
    apply(db, jid, title, now, tax)
    db.commit()


def clear_override(db: DB, jid: str, now: str) -> bool:
    _, title = _job(db, jid)
    existed = bool(_override(db, jid))
    db.execute("DELETE FROM classification_overrides WHERE job_id = ?", (jid,))
    apply(db, jid, title, now)
    db.commit()
    return existed


@dataclass
class QueueFilter:
    company: str = ""
    ats: str = ""
    title: str = ""
    max_confidence: float | None = None
    status: str = "uncategorized"
    limit: int = 50


def queue(db: DB, f: QueueFilter) -> list[tuple]:
    """Active jobs awaiting review, lowest confidence first. Overridden jobs are excluded."""
    where = ["j.status = 'active'", "NOT EXISTS (SELECT 1 FROM classification_overrides o WHERE o.job_id = j.id)"]
    params: list = []
    if f.status:
        where.append("j.classification_status = ?")
        params.append(f.status)
    if f.company:
        where.append("LOWER(j.company) LIKE ?")
        params.append(f"%{f.company.lower()}%")
    if f.ats:
        where.append("j.ats = ?")
        params.append(f.ats)
    if f.title:
        where.append("LOWER(j.title) LIKE ?")
        params.append(f"%{f.title.lower()}%")
    if f.max_confidence is not None:
        where.append("COALESCE(j.classification_confidence, 0) <= ?")
        params.append(f.max_confidence)
    return db.query(
        "SELECT j.id, j.company, j.title, j.classification_status, j.classification_confidence, "
        "j.classification_evidence FROM jobs j WHERE " + " AND ".join(where) +
        " ORDER BY COALESCE(j.classification_confidence, 0), j.id LIMIT ?",
        (*params, max(1, min(f.limit, 1000))),
    )


def stats(db: DB) -> dict:
    by_status = dict(db.query(
        "SELECT classification_status, COUNT(*) FROM jobs WHERE status = 'active' GROUP BY classification_status"))
    by_cat = dict(db.query(
        "SELECT category, COUNT(*) FROM jobs WHERE status = 'active' AND category IS NOT NULL GROUP BY category "
        "ORDER BY COUNT(*) DESC"))
    by_source = dict(db.query(
        "SELECT classification_source, COUNT(*) FROM jobs WHERE status = 'active' GROUP BY classification_source"))
    versions = dict(db.query(
        "SELECT COALESCE(classification_version, 'none'), COUNT(*) FROM jobs GROUP BY classification_version"))
    (overrides,), = db.query("SELECT COUNT(*) FROM classification_overrides")
    return {"active_by_status": by_status, "active_by_category": by_cat, "active_by_source": by_source,
            "all_by_version": versions, "overrides": overrides}
