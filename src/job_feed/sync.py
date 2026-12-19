"""One sync pass: discover, conditionally fetch, parse, guard, merge, prune."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from job_feed.adapters.base import FeedSourceAdapter
from job_feed.adapters.jobright_github import cadence_hours, catalog_due
from job_feed.merge import FreshSource, MergeReport, apply, prune
from job_feed.models import CollectorState, RepoRecord, SourceSnapshot

FETCH_FAILED = "fetch failed: "


@dataclass
class SyncReport:
    baseline_run: bool
    catalog_refreshed: bool
    fetched: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    degraded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    merge: MergeReport = field(default_factory=MergeReport)
    pruned: list[str] = field(default_factory=list)


def _set(repo: RepoRecord, **kw) -> RepoRecord:
    return repo.model_copy(update=kw)


def _needs_fetch(repo: RepoRecord, *, due: bool, force: bool) -> bool:
    if force or repo.last_classified_at is None:
        return True
    if repo.classification in ("directory", "unrelated"):
        return due  # non-feed repos are only re-checked on the daily catalog refresh
    return due or repo.pushed_at != repo.synced_pushed_at


def run_sync(state: CollectorState, adapter: FeedSourceAdapter, now: datetime, *,
             refresh_catalog: bool = False, force: bool = False) -> SyncReport:
    due = refresh_catalog or catalog_due(state, now)
    report = SyncReport(baseline_run=not state.listings, catalog_refreshed=due)
    repos = adapter.discover(state, refresh=due, now=now)  # failure here aborts the run: nothing is published
    fresh: list[FreshSource] = []

    for name, repo in repos.items():
        if not _needs_fetch(repo, due=due, force=force):
            continue
        if adapter.budget_exhausted:
            report.skipped.append(name)
            continue
        snap = state.snapshots.get(name)
        try:
            fr = adapter.fetch(repo, force=force)
        except Exception as e:  # one bad source never sinks the others
            msg = f"{FETCH_FAILED}{e}"[:300]
            repos[name] = _set(repo, last_error=msg, health_status="degraded" if snap else "error")
            report.failed[name] = msg
            continue
        repo = _set(repo, synced_pushed_at=repo.pushed_at, last_synced_at=now)
        if fr.commit_dates:
            repo = _set(repo, readme_update_interval_hours=cadence_hours(fr.commit_dates),
                        readme_commits_sampled=len(fr.commit_dates))
        if fr.committed_at:
            repo = _set(repo, last_readme_commit_at=fr.committed_at, last_readme_commit_sha=fr.commit_sha)
        if not fr.changed:
            if repo.last_error and repo.last_error.startswith(FETCH_FAILED):
                repo = _set(repo, last_error=None, health_status="healthy" if repo.is_feed else "non_feed")
            repos[name] = repo
            report.unchanged.append(name)
            continue

        content = fr.content or ""
        parsed = adapter.parse(content)
        described = adapter.describe(repo, content, parsed, now)
        counts = dict(rows_parsed=len(parsed.rows), malformed_row_count=parsed.malformed_row_count,
                      malformed_samples=parsed.malformed_samples[:5])
        had_rows = bool(snap and snap.listing_ids)
        if described.is_feed and parsed.rows:
            repo = _set(described, health_status="healthy", last_error=None, readme_etag=fr.etag, **counts)
            fresh.append(FreshSource(repo, parsed.rows, fr.committed_at or now, first_ingest=snap is None))
            report.fetched.append(name)
        elif had_rows:
            # A healthy source broke: keep its last valid listings, say why, and wait for a fix upstream.
            why = ("0 valid rows after parsing" if described.is_feed
                   else f"now looks {described.classification}: {described.classification_reason}")
            repo = _set(repo, health_status="degraded", last_error=f"parse: {why}"[:300], **counts)
            report.degraded.append(name)
        elif described.is_feed:
            repo = _set(described, health_status="degraded", last_error="parse: no valid job rows", **counts)
            report.degraded.append(name)
        else:
            repo = _set(described, health_status="non_feed", last_error=None, readme_etag=fr.etag, **counts)
            report.fetched.append(name)
        repos[name] = repo

    stale = set()
    for name, repo in repos.items():
        is_stale = adapter.staleness(repo, now)
        health = repo.health_status
        if health in ("healthy", "stale"):
            health = "stale" if is_stale else "healthy"
        repos[name] = _set(repo, is_stale=is_stale, health_status=health)
        if is_stale:
            stale.add(name)

    dead = (set(state.repos) - set(repos)) | {
        n for n, r in repos.items() if not r.is_feed and r.health_status == "non_feed" and n in state.snapshots}
    report.merge = apply(state, fresh, now=now, stale_sources=stale, dead_sources=dead)
    for src in fresh:
        name = src.repo.full_name
        state.snapshots[name] = SourceSnapshot(commit_sha=src.repo.last_readme_commit_sha,
                                               snapshot_at=src.snapshot_at, synced_at=now,
                                               listing_ids=report.merge.present_by_source.get(name, []))
    for name in dead:
        state.snapshots.pop(name, None)
    state.repos = dict(sorted(repos.items()))
    if due:
        state.catalog_refreshed_at = now
    report.pruned = prune(state, now)
    return report
