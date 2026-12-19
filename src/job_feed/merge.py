"""Cross-source deduplication, first/last-seen tracking, disappearance and 90-day retention."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from job_feed.models import CollectorState, Listing, RawRow, RepoRecord, SourceMembership
from job_feed.normalize import (
    SPONSORSHIP_RANK,
    UNKNOWN,
    canonical_url,
    listing_id,
    parse_date,
    sponsorship,
)

RETENTION = timedelta(days=90)
_TEXT_FIELDS = ("company", "title", "url", "location", "work_model", "level")
_DATE_FIELDS = ("source_date_raw", "posted_date", "posted_date_precision", "date_inferred")


@dataclass
class FreshSource:
    """One source parsed this run: its record, its rows and the time its content was written."""

    repo: RepoRecord
    rows: list[RawRow]
    snapshot_at: datetime
    first_ingest: bool  # no earlier valid snapshot: its rows are a baseline seed, not "new jobs"


@dataclass
class MergeReport:
    new_ids: list[str] = field(default_factory=list)
    removed_ids: list[str] = field(default_factory=list)
    returned_ids: list[str] = field(default_factory=list)
    pruned_ids: list[str] = field(default_factory=list)
    present_by_source: dict[str, list[str]] = field(default_factory=dict)


def seen_day(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def normalize_row(row: RawRow, snapshot_at: datetime) -> dict[str, Any]:
    lid, kind, jid = listing_id(row.posting_url, row.company, row.title, row.location)
    posted, precision, inferred = parse_date(row.date_raw, snapshot_at)
    return dict(
        id=lid, id_kind=kind, jobright_id=jid, company=row.company, title=row.title,
        url=canonical_url(row.posting_url), location=row.location, locations=list(row.locations),
        work_model=row.work_model, level=row.level, sponsorship=sponsorship(row.sponsorship_raw),
        sponsorship_raw=row.sponsorship_raw, source_date_raw=row.date_raw, posted_date=posted,
        posted_date_precision=precision, date_inferred=inferred)


def _known(v: Any) -> bool:
    return v not in (None, "", UNKNOWN, [])


def combine(candidates: list[dict[str, Any]], existing: Listing | None) -> dict[str, Any]:
    """One set of fields from every source listing the job (sources in full-name order).

    Text fields take the first known value; the posting date prefers an exact day over an inferred
    one; sponsorship keeps the most specific claim. Fields no fresh source knows keep their old value.
    """
    out: dict[str, Any] = {}
    for f in (*_TEXT_FIELDS, "locations"):
        out[f] = next((c[f] for c in candidates if _known(c[f])), None)
    dated = sorted((c for c in candidates if c["posted_date"]),
                   key=lambda c: 0 if c["posted_date_precision"] == "day" else 1)
    pick = dated[0] if dated else candidates[0]
    out.update({f: pick[f] for f in _DATE_FIELDS})
    best = max(candidates, key=lambda c: SPONSORSHIP_RANK[c["sponsorship"]])
    out["sponsorship"], out["sponsorship_raw"] = best["sponsorship"], best["sponsorship_raw"]
    if existing is not None:
        for f in (*_TEXT_FIELDS, "locations"):
            if not _known(out[f]):
                out[f] = getattr(existing, f)
        if not out["posted_date"] and existing.posted_date:
            out.update({f: getattr(existing, f) for f in _DATE_FIELDS})
        if SPONSORSHIP_RANK[existing.sponsorship] > SPONSORSHIP_RANK[out["sponsorship"]]:
            out["sponsorship"], out["sponsorship_raw"] = existing.sponsorship, existing.sponsorship_raw
    out["company"] = out["company"] or UNKNOWN
    out["title"] = out["title"] or UNKNOWN
    out["location"] = out["location"] or UNKNOWN
    out["work_model"] = out["work_model"] or UNKNOWN
    out["level"] = out["level"] or UNKNOWN
    out["locations"] = out["locations"] or []
    return out


def apply(state: CollectorState, fresh: list[FreshSource], *, now: datetime,
          stale_sources: set[str], dead_sources: set[str]) -> MergeReport:
    """Fold this run's fresh snapshots into state.

    A listing goes inactive only when every source carrying it either re-parsed cleanly without it
    or no longer exists (`dead_sources`). Sources that failed or degraded are in neither set, so the
    listings they carried stay exactly as they were.
    """
    report = MergeReport()
    # Last-seen is the UTC day a listing was last confirmed upstream. Sources rewrite their READMEs
    # hourly; a day-grained value keeps unchanged listings byte-identical between hourly runs.
    seen = seen_day(now)
    fresh = sorted(fresh, key=lambda f: f.repo.full_name)
    candidates: dict[str, list[tuple[FreshSource, dict[str, Any]]]] = {}
    for src in fresh:
        ids = []
        for row in src.rows:
            fields = normalize_row(row, src.snapshot_at)
            if fields["id"] in candidates and any(s is src for s, _ in candidates[fields["id"]]):
                continue  # the same posting twice in one README
            candidates.setdefault(fields["id"], []).append((src, fields))
            ids.append(fields["id"])
        report.present_by_source[src.repo.full_name] = sorted(set(ids))

    for lid, pairs in sorted(candidates.items()):
        existing = state.listings.get(lid)
        merged = combine([f for _, f in pairs], existing)
        if existing is None:
            first = pairs[0][1]
            listing = Listing(
                id=lid, id_kind=first["id_kind"], jobright_id=first["jobright_id"], first_seen_at=now,
                last_seen_at=seen, is_baseline_record=all(s.first_ingest for s, _ in pairs), **merged)
            state.listings[lid] = listing
            report.new_ids.append(lid)
        else:
            listing = existing.model_copy(update={**merged, "last_seen_at": seen})
            state.listings[lid] = listing
        by_repo = {m.repo: m for m in listing.sources}
        for src, _ in pairs:
            r = src.repo
            m = by_repo.get(r.full_name)
            if m is None:
                by_repo[r.full_name] = SourceMembership(
                    repo=r.full_name, category=r.category, role_track=r.role_track, repo_url=r.html_url,
                    first_seen_in_source_at=now, last_seen_in_source_at=seen, active_in_source=True,
                    source_is_stale=r.full_name in stale_sources)
            else:
                by_repo[r.full_name] = m.model_copy(update=dict(
                    category=r.category, role_track=r.role_track, repo_url=r.html_url,
                    last_seen_in_source_at=seen, active_in_source=True))
        listing.sources = [by_repo[k] for k in sorted(by_repo)]

    present = {name: set(ids) for name, ids in report.present_by_source.items()}
    for lid, listing in state.listings.items():
        changed = False
        members = []
        for m in listing.sources:
            gone_here = (m.repo in present and lid not in present[m.repo]) or m.repo in dead_sources
            stale = m.repo in stale_sources
            if (gone_here and m.active_in_source) or m.source_is_stale != stale:
                m = m.model_copy(update=dict(active_in_source=m.active_in_source and not gone_here,
                                             source_is_stale=stale))
                changed = True
            members.append(m)
        if changed:
            listing.sources = members
        active = any(m.active_in_source for m in listing.sources)
        if active != listing.is_active_upstream:
            listing.is_active_upstream = active
            listing.removed_from_source_at = None if active else now
            (report.returned_ids if active else report.removed_ids).append(lid)
    return report


def prune(state: CollectorState, now: datetime, retention: timedelta = RETENTION) -> list[str]:
    """Drop listings that have been off every source for longer than the retention window."""
    cutoff = now - retention
    gone = sorted(lid for lid, lst in state.listings.items()
                  if not lst.is_active_upstream and lst.last_seen_at < cutoff)
    for lid in gone:
        del state.listings[lid]
    for snap in state.snapshots.values():
        if any(i in gone for i in snap.listing_ids):
            snap.listing_ids = [i for i in snap.listing_ids if i not in gone]
    return gone
