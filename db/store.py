"""Database access for SQLite (local dev) and Postgres with one SQL dialect.

DATABASE_URL: sqlite:///relative.db, sqlite:////absolute.db, sqlite:///:memory:, or postgresql://...
SQL here uses "?" placeholders; they become "%s" on Postgres.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

from ingest.dedupe import Group, preference, same_job
from ingest.normalize import Job

MIGRATIONS = Path(__file__).parent / "migrations"
DEFAULT_URL = "sqlite:///data/jobs.db"


class DB:
    def __init__(self, url: str) -> None:
        self.url = url
        if url.startswith("sqlite:///"):
            path = url.removeprefix("sqlite:///")
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(path)
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.dialect = "sqlite"
        elif url.startswith(("postgresql://", "postgres://")):
            import psycopg

            self.conn = psycopg.connect(url)
            self.dialect = "postgres"
        else:
            raise ValueError("DATABASE_URL must start with sqlite:/// or postgresql://")

    def _run(self, sql: str, params: Sequence):
        cur = self.conn.cursor()
        if params:
            cur.execute(sql.replace("?", "%s") if self.dialect == "postgres" else sql, tuple(params))
        else:
            cur.execute(sql)  # no placeholder parsing, so "%" in LIKE patterns is safe
        return cur

    def execute(self, sql: str, params: Sequence = ()) -> None:
        self._run(sql, params)

    def query(self, sql: str, params: Sequence = ()) -> list[tuple]:
        return list(self._run(sql, params).fetchall())

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def connect(url: str | None = None) -> DB:
    db = DB(url or os.environ.get("DATABASE_URL") or DEFAULT_URL)
    migrate(db)
    return db


DIALECTS = ("sqlite", "postgres")


def migration_files(dialect: str) -> list[tuple[str, Path]]:
    """(version, path) in order. NNNN_name.sql runs everywhere; NNNN_name.<dialect>.sql only on that dialect.
    A dialect-specific file shares its version with nothing else, e.g. 0003_fts for 0003_fts.sqlite.sql."""
    out = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        parts = path.name.removesuffix(".sql").split(".")
        if len(parts) == 2:
            if parts[1] not in DIALECTS:
                raise ValueError(f"unknown dialect in migration {path.name}")
            if parts[1] != dialect:
                continue
        elif len(parts) != 1:
            raise ValueError(f"bad migration name {path.name}")
        out.append((parts[0], path))
    return out


def pending_migrations(db: DB) -> list[str]:
    """Versions not yet applied, without changing anything (safe for a read-only role)."""
    try:
        done = {r[0] for r in db.query("SELECT version FROM schema_migrations")}
    except Exception:  # no schema_migrations table yet
        db.conn.rollback()
        done = set()
    return [v for v, _ in migration_files(db.dialect) if v not in done]


def migrate(db: DB) -> list[str]:
    """Apply pending migrations, each in order and recorded in schema_migrations. Migrations are additive."""
    db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    done = {r[0] for r in db.query("SELECT version FROM schema_migrations")}
    applied = []
    for version, path in migration_files(db.dialect):
        if version in done:
            continue
        for statement in _statements(path.read_text()):
            db.execute(statement)
        db.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, CURRENT_TIMESTAMP)", (version,))
        db.commit()
        applied.append(version)
    db.commit()
    return applied


BREAKPOINT = "-- statement-breakpoint"


def _statements(sql: str) -> Iterable[str]:
    """Split a migration into statements. A file that has lines consisting only of BREAKPOINT is split
    there (trigger bodies contain semicolons); any other file is split on ";". Comment lines are dropped."""
    lines = sql.splitlines()
    if any(line.strip() == BREAKPOINT for line in lines):
        chunks, cur = [], []
        for line in lines:
            if line.strip() == BREAKPOINT:
                chunks.append(cur)
                cur = []
            elif not line.strip().startswith("--"):
                cur.append(line)
        chunks.append(cur)
        out = ("\n".join(c).strip() for c in chunks)
        return (c[:-1].rstrip() if c.endswith(";") and not c.upper().endswith("END;") else c for c in out if c)
    body = "\n".join(line for line in lines if not line.strip().startswith("--"))
    return (chunk.strip() for chunk in body.split(";") if chunk.strip())


def job_id(ats: str, external_id: str) -> str:
    return "j_" + hashlib.sha256(f"{ats}:{external_id}".encode()).hexdigest()[:20]


def known_urls(db: DB, ats: str, company_slug: str) -> dict[str, str]:
    if ats == "workday":  # known = already has its detail (description); the rest get details in later runs
        rows = db.query(
            "SELECT p.external_id, p.apply_url FROM job_postings p JOIN jobs j ON j.id = p.job_id "
            "WHERE p.ats = ? AND p.company_slug = ? AND COALESCE(j.description, '') <> ''", (ats, company_slug))
        return dict(rows)
    rows = db.query(
        "SELECT external_id, apply_url FROM job_postings WHERE ats = ? AND company_slug = ?", (ats, company_slug)
    )
    return dict(rows)


def _find_existing(db: DB, group: Group) -> str | None:
    for m in group.members:
        rows = db.query("SELECT job_id FROM job_postings WHERE ats = ? AND external_id = ?", (m.ats, m.external_id))
        if rows:
            return rows[0][0]
    member_ats = sorted({m.ats for m in group.members})
    # Candidates: same company, not expired, with no posting on any of this group's ATSs (same ATS means a
    # different posting, not a duplicate). The filter runs inside the database: one query per new job instead
    # of one per candidate, which made a never-fetched board with n jobs cost ~n²/2 queries.
    marks = ", ".join("?" * len(member_ats))
    rows = db.query(
        "SELECT j.id, j.title_norm, j.company_norm, j.location_norm FROM jobs j WHERE j.company_norm = ? "
        "AND j.status <> 'expired' AND NOT EXISTS (SELECT 1 FROM job_postings p WHERE p.job_id = j.id "
        f"AND p.ats IN ({marks})) ORDER BY j.first_seen_at, j.id",
        (group.primary.keys[1], *member_ats),
    )
    for jid, t, c, loc in rows:
        if any(same_job(m.keys, (t, c, loc)) for m in group.members):
            return jid
    return None


_FIELDS = (
    "ats, company_slug, external_id, title, company, location, work_model, description, apply_url, "
    "apply_url_kind, posted_at, fetched_at, title_norm, company_norm, location_norm, source_meta"
)
_NFIELDS = _FIELDS.count(",") + 1


def _values(job: Job) -> tuple:
    return (
        job.ats,
        job.company_slug,
        job.external_id,
        job.title,
        job.company,
        job.location,
        job.work_model,
        job.description,
        job.apply_url,
        job.apply_url_kind,
        job.posted_at,
        job.fetched_at,
        *job.keys,
        job.structured,
    )


def upsert_groups(db: DB, groups: list[Group], now: str) -> dict[str, int]:
    from db.classification import apply as classify_job  # local imports: both modules import this one
    from db.enrichment import apply as enrich_job
    from ingest.enrich import ENRICH_VERSION
    from ingest.taxonomy import load as load_taxonomy

    taxonomy_version = load_taxonomy().version
    counts = {"new": 0, "updated": 0, "classify_errors": 0, "unchanged": 0}
    for group in groups:
        primary = group.primary
        jid = _find_existing(db, group)
        before = _content(db, jid) if jid is not None else None
        if jid is None:
            jid = job_id(primary.ats, primary.external_id)
            db.execute(
                f"INSERT INTO jobs (id, {_FIELDS}, first_seen_at, last_seen_at, status, status_changed_at) "
                f"VALUES ({', '.join(['?'] * (_NFIELDS + 1))}, ?, ?, 'active', ?)",
                (jid, *_values(primary), now, now, now),
            )
            counts["new"] += 1
        else:
            _update(db, jid, primary, now)
            counts["updated"] += 1
        for m in group.members:
            db.execute(
                "INSERT INTO job_postings (ats, external_id, company_slug, job_id, apply_url, fetched_at, "
                "last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (ats, external_id) DO UPDATE SET "
                "company_slug = excluded.company_slug, job_id = excluded.job_id, apply_url = excluded.apply_url, "
                "fetched_at = excluded.fetched_at, last_seen_at = excluded.last_seen_at",
                (m.ats, m.external_id, m.company_slug, jid, m.apply_url, m.fetched_at, now),
            )
        if before is not None and _content(db, jid) == before and before[-3:] == (
                taxonomy_version, ENRICH_VERSION, True):
            # Classification and enrichment are deterministic in these inputs and already current: re-running
            # them for every job on every board each hour cost minutes per run and changed nothing.
            counts["unchanged"] += 1
            continue
        ((title,),) = db.query("SELECT title FROM jobs WHERE id = ?", (jid,))
        try:
            classify_job(db, jid, title, now)
        except Exception as e:  # the job is kept either way; it stays 'pending' with the error recorded
            counts["classify_errors"] += 1
            db.execute(
                "UPDATE jobs SET classification_status = 'pending', classification_evidence = ? WHERE id = ?",
                (json.dumps({"error": type(e).__name__}), jid),
            )
        try:
            enrich_job(db, jid, now)
        except Exception as e:  # kept either way; enrich_version stays NULL so backfill retries it
            counts["enrich_errors"] = counts.get("enrich_errors", 0) + 1
            db.execute("UPDATE jobs SET enrich_version = NULL, work_mode_evidence = ? WHERE id = ?",
                       (f"enrichment error: {type(e).__name__}", jid))
    db.commit()
    return counts


def _content(db: DB, jid: str) -> tuple:
    """The inputs classification and enrichment read, plus their stored versions and whether both finished."""
    ((title, location, description, meta, cver, ever, cstatus),) = db.query(
        "SELECT title, location, description, source_meta, classification_version, enrich_version, "
        "classification_status FROM jobs WHERE id = ?", (jid,))
    return (title, location, description, meta, cver, ever, cstatus not in (None, "pending"))


def _update(db: DB, jid: str, job: Job, now: str) -> None:
    """Refresh a stored job. Its apply_url is replaced only by an equally or more direct one."""
    ((ats, ext, kind, description, posted_at, status, old_mode, old_meta),) = db.query(
        "SELECT ats, external_id, apply_url_kind, description, posted_at, status, work_model, source_meta "
        "FROM jobs WHERE id = ?", (jid,)
    )
    current = Job(
        external_id=ext,
        ats=ats,
        company_slug="",
        title="",
        company="",
        location="",
        description=description,
        apply_url="",
        posted_at=posted_at,
        fetched_at="",
        apply_url_kind=kind,
    )
    if (ats, ext) == (job.ats, job.external_id) or preference(job) <= preference(current):
        db.execute(f"UPDATE jobs SET ({_FIELDS}) = ({', '.join(['?'] * _NFIELDS)}) WHERE id = ?", (*_values(job), jid))
        if not job.description and description:  # SmartRecruiters/Workday re-runs skip the detail call
            db.execute("UPDATE jobs SET description = ? WHERE id = ?", (description, jid))
        if not job.work_model and old_mode:
            db.execute("UPDATE jobs SET work_model = ? WHERE id = ?", (old_mode, jid))
        if job.structured in ("", "{}") and old_meta and old_meta != "{}":
            db.execute("UPDATE jobs SET source_meta = ? WHERE id = ?", (old_meta, jid))
        # posted_at is the original posting time: keep the earliest known value. A board that later drops
        # its publish date (Greenhouse then falls back to updated_at) must not make an old job look new.
        if posted_at and (not job.posted_at or job.posted_at > posted_at):
            db.execute("UPDATE jobs SET posted_at = ? WHERE id = ?", (posted_at, jid))
    if status != "active":
        ((closed_at,),) = db.query("SELECT status_changed_at FROM jobs WHERE id = ?", (jid,))
        if closed_at:
            db.execute("INSERT INTO job_reopens (job_id, closed_at, reopened_at) VALUES (?, ?, ?)",
                       (jid, closed_at, now))
        db.execute("UPDATE jobs SET status_changed_at = ? WHERE id = ?", (now, jid))
    db.execute("UPDATE jobs SET last_seen_at = ?, status = 'active', missed_polls = 0 WHERE id = ?", (now, jid))


def quarantine(db: DB, ats: str, company_slug: str, raw: dict, reason: str, now: str) -> None:
    db.execute(
        "INSERT INTO quarantine (ats, company_slug, external_id, title, apply_url, reason, seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (ats, company_slug, external_id) DO UPDATE SET "
        "title = excluded.title, apply_url = excluded.apply_url, reason = excluded.reason, "
        "seen_at = excluded.seen_at",
        (
            ats,
            company_slug,
            str(raw.get("external_id") or "")[:200],
            str(raw.get("title") or "")[:300],
            str(raw.get("apply_url") or "")[:2000],
            reason[:500],
            now,
        ),
    )


CLOSE_AFTER_MISSES = 2  # consecutive clean fetches of all of a job's boards without it


def close_missing(db: DB, boards: set[tuple[str, str]], run_started: str, now: str) -> int:
    """A job whose every posting sits on a board fetched successfully this run, none of them seen this run,
    has missed a poll. After CLOSE_AFTER_MISSES consecutive misses it was taken down by the employer: mark it
    closed (it leaves the feed). One clean miss alone never closes a job."""
    if not boards:
        return 0
    rows = db.query(
        "SELECT j.id, j.missed_polls FROM jobs j WHERE j.status = 'active' AND NOT EXISTS ("
        "SELECT 1 FROM job_postings p WHERE p.job_id = j.id AND p.last_seen_at >= ?)",
        (run_started,),
    )
    closed = 0
    for jid, missed in rows:
        on = set(db.query("SELECT ats, company_slug FROM job_postings WHERE job_id = ?", (jid,)))
        if not on or not on <= boards:
            continue
        if missed + 1 >= CLOSE_AFTER_MISSES:
            db.execute("UPDATE jobs SET status = 'closed', status_changed_at = ?, missed_polls = ? WHERE id = ?",
                       (now, missed + 1, jid))
            closed += 1
        else:
            db.execute("UPDATE jobs SET missed_polls = ? WHERE id = ?", (missed + 1, jid))
    db.commit()
    return closed


def touch_board(db: DB, ats: str, company_slug: str, now: str) -> None:
    """A board answered 304: mark every posting on it (and its active jobs) as seen now."""
    db.execute("UPDATE job_postings SET last_seen_at = ? WHERE ats = ? AND company_slug = ?", (now, ats, company_slug))
    db.execute("UPDATE jobs SET last_seen_at = ?, missed_polls = 0 WHERE status = 'active' AND id IN "
               "(SELECT job_id FROM job_postings WHERE ats = ? AND company_slug = ?)", (now, ats, company_slug))


def load_validators(db: DB) -> dict[str, dict[str, str]]:
    try:
        rows = db.query("SELECT url, etag, last_modified FROM http_cache")
    except Exception:  # noqa: BLE001 (a database from before migration 0007 has no table yet)
        return {}
    return {url: {k: v for k, v in (("etag", etag), ("last_modified", lm)) if v} for url, etag, lm in rows}


def save_validators(db: DB, validators: dict[str, dict[str, str]], now: str) -> None:
    db.execute("DELETE FROM http_cache")
    for url, v in sorted(validators.items()):
        db.execute("INSERT INTO http_cache (url, etag, last_modified, updated_at) VALUES (?, ?, ?, ?)",
                   (url, v.get("etag"), v.get("last_modified"), now))
    db.commit()


def log_ingest(
    db: DB,
    run_at: str,
    ats: str,
    company_slug: str,
    outcome: str,
    seen: int = 0,
    quarantined: int = 0,
    message: str = "",
) -> None:
    db.execute(
        "INSERT INTO ingest_log (run_at, ats, company_slug, outcome, jobs_seen, quarantined, message) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_at, ats, company_slug, outcome, seen, quarantined, message[:500]),
    )
    db.commit()
