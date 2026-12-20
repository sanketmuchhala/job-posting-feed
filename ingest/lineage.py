"""Posting lineage, reposts and observational staleness. Deterministic, no LLM.

Everything here describes what the public ATS boards showed and when. Nothing labels a posting or an
employer: a long-open or recycled posting may be evergreen multi-headcount hiring, a hard-to-fill role,
or an unclosed requisition. OBSERVATIONAL_NOTE goes with every published number.

lineage_id  sha256("{company_slug}|{title_norm}|{location_norm}")[:16], where title_norm drops requisition
            ids and parenthetical noise and location_norm is "city-region-country", "remote-us",
            "remote-global" or "remote-{country}". A new posting whose description's 64-bit SimHash (3-word
            shingles) is within Hamming distance SIMHASH_MAX of an earlier posting at the same company and
            location joins that posting's lineage (same job description under a tweaked title).
repost      counted per lineage, from the postings' own timelines (so it can always be recomputed):
            (a) a posting of the lineage appears REAPPEAR_HOURS or more after an earlier one closed, or the
                same posting reopens after that long; or
            (b) a new posting appears within SUCCESSOR_HOURS (either side) of an earlier one closing.
            repost_count_90d counts such events in the last 90 days.
staleness   fresh (≤7 days open, 0 reposts) | active (8–30 days, ≤1) | extended (31–60 days, or 2 reposts)
            | evergreen_or_stalled (>60 days, or ≥3 reposts).
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

OBSERVATIONAL_NOTE = ("days_open and repost_count_90d reflect public ATS snapshot observations only, "
                      "not employer hiring intent.")
STALE_NOTE = ("Observed open >60 days or recycled ≥3 times in 90 days on the employer's ATS. May reflect evergreen "
              "multi-headcount hiring, hard-to-fill specialty roles, or unclosed requisitions.")
TIERS = ("fresh", "active", "extended", "evergreen_or_stalled")
SIMHASH_MAX = 4
REAPPEAR_HOURS = 48
SUCCESSOR_HOURS = 72
WINDOW_DAYS = 90

REQ_ID = re.compile(r"\b(?:R|REQ|AMZ|JR|ID)[-_#]?\d+(?:\.\d+)?\b", re.I)
PAREN_NOISE = re.compile(r"\((?:remote|hybrid|onsite|on-site|us|usa|202\d|multiple[^)]*)\)", re.I)
MULTI = re.compile(r"\s+-\s+multiple positions?\b", re.I)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def title_norm(title: str) -> str:
    t = MULTI.sub("", PAREN_NOISE.sub("", REQ_ID.sub("", title or "")))
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def location_norm(city: str | None, region: str | None, country: str | None, work_mode: str | None,
                  remote_scope: str | None, raw: str = "") -> str:
    if (work_mode or "") == "remote":
        if (country or "").upper() == "US" or (remote_scope or "").lower() in ("us", "us-only", "united states"):
            return "remote-us"
        if country:
            return f"remote-{country.lower()}"
        return "remote-global"
    parts = [p for p in (city, region, country) if p]
    if parts:
        return re.sub(r"[^a-z0-9]+", "-", "-".join(parts).lower()).strip("-")
    return re.sub(r"[^a-z0-9]+", "-", (raw or "unknown").lower()).strip("-")[:60] or "unknown"


def lineage_key(company_slug: str, title: str, loc_norm: str) -> str:
    raw = f"{(company_slug or '').lower()}|{title_norm(title)}|{loc_norm.lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


SIMHASH_WORDS = 300


def simhash(text: str) -> int | None:
    """64-bit SimHash over 3-word shingles of the first SIMHASH_WORDS words of the description without its
    legal footer (the role-specific part: the shared company boilerplate at the end would make unrelated
    roles look alike). None when there is too little text to fingerprint."""
    from ingest.public import jd_markdown
    words = re.findall(r"[a-z0-9]+", jd_markdown(text or "", limit=100_000).lower())[:SIMHASH_WORDS]
    if len(words) < 20:
        return None
    weights = [0] * 64
    for i in range(len(words) - 2):
        h = int.from_bytes(hashlib.blake2b(" ".join(words[i:i + 3]).encode(), digest_size=8).digest(), "big")
        for bit in range(64):
            weights[bit] += 1 if h >> bit & 1 else -1
    return sum(1 << bit for bit in range(64) if weights[bit] > 0)


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def days_open(posted_at: str | None, first_seen_at: str | None, now: datetime) -> int:
    """Whole days since the posting first appeared: the ATS's own publish date when it gives one (and it is
    earlier), else when this pipeline first saw it."""
    stamps = [t for t in (parse_ts(posted_at), parse_ts(first_seen_at)) if t]
    if not stamps:
        return 0
    return max(0, (now - min(stamps)).days)


def staleness(days: int, reposts: int) -> str:
    if days <= 7 and reposts == 0:
        return "fresh"
    if days <= 30 and reposts <= 1:
        return "active"
    if days <= 60 and reposts <= 2:
        return "extended"
    return "evergreen_or_stalled"


def stamp(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ----- database passes -----

def pipeline_start(db) -> str:
    """When this pipeline began observing (earliest first_seen_at), fixed once recorded."""
    rows = db.query("SELECT value FROM pipeline_meta WHERE key = 'pipeline_start'")
    if rows:
        return rows[0][0]
    ((first,),) = db.query("SELECT MIN(first_seen_at) FROM jobs")
    value = first or stamp(datetime.now(UTC))
    db.execute("INSERT INTO pipeline_meta (key, value) VALUES ('pipeline_start', ?)", (value,))
    db.commit()
    return value


def assign(db, now: datetime, limit: int | None = None) -> int:
    """Give jobs without one a lineage_id (oldest first, so earlier postings anchor lineages); at most LIMIT."""
    rows = db.query(
        "SELECT id, company_slug, title, city, region, country, work_mode, remote_scope, location, description "
        "FROM jobs WHERE lineage_id IS NULL ORDER BY first_seen_at, id" + (f" LIMIT {int(limit)}" if limit else ""))
    if not rows:
        return 0
    cutoff = stamp(now - timedelta(days=WINDOW_DAYS))
    prints: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    for slug, loc, sh, lid in db.query(
            "SELECT company_slug, lineage_loc, simhash, lineage_id FROM jobs "
            "WHERE simhash IS NOT NULL AND lineage_id IS NOT NULL AND last_seen_at >= ?", (cutoff,)):
        prints[(slug, loc)].append((int(sh, 16), lid))
    for jid, slug, title, city, region, country, mode, scope, raw_loc, description in rows:
        loc = location_norm(city, region, country, mode, scope, raw_loc)
        lid = lineage_key(slug, title, loc)
        sh = simhash(description)
        if sh is not None:
            near = [other for value, other in prints[(slug, loc)] if hamming(value, sh) <= SIMHASH_MAX]
            if near and lid not in near:
                lid = near[0]
            prints[(slug, loc)].append((sh, lid))
        db.execute("UPDATE jobs SET lineage_id = ?, lineage_loc = ?, simhash = ? WHERE id = ?",
                   (lid, loc, f"{sh:016x}" if sh is not None else None, jid))
    db.commit()
    return len(rows)


def lineage_events(postings: list[tuple[datetime, datetime | None]],
                   reopens: list[tuple[datetime, datetime]]) -> list[datetime]:
    """Repost events of one lineage. postings: (first_seen, closed_at or None), any order.
    reopens: (closed_at, reopened_at) of the same posting coming back."""
    events = []
    ordered = sorted(postings, key=lambda p: p[0])
    for i, (seen, _) in enumerate(ordered):
        for _earlier_seen, earlier_closed in ordered[:i]:
            if earlier_closed is None:
                continue
            gap = (seen - earlier_closed).total_seconds() / 3600
            if gap >= REAPPEAR_HOURS or abs(gap) <= SUCCESSOR_HOURS:
                events.append(max(seen, earlier_closed))
                break  # one event per new posting
    for closed, reopened in reopens:
        if (reopened - closed).total_seconds() / 3600 >= REAPPEAR_HOURS:
            events.append(reopened)
    return events


def recount(db, now: datetime) -> int:
    """Recompute repost_count_90d for every job from the lineage timelines. Returns jobs with reposts."""
    cutoff = now - timedelta(days=WINDOW_DAYS)
    postings: dict[str, list[tuple[datetime, datetime | None]]] = defaultdict(list)
    for lid, first, status, changed in db.query(
            "SELECT lineage_id, first_seen_at, status, status_changed_at FROM jobs WHERE lineage_id IS NOT NULL"):
        seen = parse_ts(first)
        if seen:
            postings[lid].append((seen, parse_ts(changed) if status != "active" else None))
    reopens: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for lid, closed, reopened in db.query(
            "SELECT j.lineage_id, r.closed_at, r.reopened_at FROM job_reopens r JOIN jobs j ON j.id = r.job_id "
            "WHERE j.lineage_id IS NOT NULL"):
        c, o = parse_ts(closed), parse_ts(reopened)
        if c and o:
            reopens[lid].append((c, o))
    counts = {}
    for lid in set(postings) | set(reopens):
        if len(postings[lid]) < 2 and not reopens[lid]:
            continue
        n = sum(1 for e in lineage_events(postings[lid], reopens[lid]) if e >= cutoff)
        if n:
            counts[lid] = n
    db.execute("UPDATE jobs SET repost_count_90d = 0 WHERE repost_count_90d <> 0")
    for lid, n in counts.items():
        db.execute("UPDATE jobs SET repost_count_90d = ? WHERE lineage_id = ?", (n, lid))
    db.commit()
    ((with_reposts,),) = db.query("SELECT COUNT(*) FROM jobs WHERE repost_count_90d > 0")
    return with_reposts


def run(db, now: datetime | None = None, limit: int | None = None) -> dict[str, int]:
    now = now or datetime.now(UTC)
    pipeline_start(db)
    assigned = assign(db, now, limit)
    return {"assigned": assigned, "with_reposts": recount(db, now)}
