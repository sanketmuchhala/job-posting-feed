"""Collector-owned freshness metadata. API readers never update this table."""
from datetime import UTC, datetime


def now():
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def started(db):
    db.execute("UPDATE collection_state SET last_started_at = ?, health = 'running' WHERE id = 1", (now(),))
    db.commit()


def completed(db, report):
    success = report.boards_ok > 0
    health = ('degraded' if report.boards_failed else 'healthy') if success else 'failed'
    stamp = now()
    db.execute("UPDATE collection_state SET last_completed_at = ?, health = ?, "
               "revision = revision + ?, last_successful_at = CASE WHEN ? = 1 THEN ? "
               "ELSE last_successful_at END WHERE id = 1", (stamp, health, int(success), int(success), stamp))
    db.commit()


def failed(db):
    db.execute("UPDATE collection_state SET last_completed_at = ?, health = 'failed' WHERE id = 1", (now(),))
    db.commit()
