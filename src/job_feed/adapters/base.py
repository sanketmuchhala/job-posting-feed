"""The boundary every feed source implements.

Sync, merge, validation and publishing only talk to this protocol, so another source (SimplifyJobs,
SpeedyApply, a Greenhouse/Lever/Ashby board) plugs in without touching the rest of the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from job_feed.models import CollectorState, ParseResult, RepoRecord


@dataclass
class FetchResult:
    """One source's content check. `changed=False` means: keep using the last valid snapshot."""

    changed: bool
    content: str | None = None
    commit_sha: str | None = None
    committed_at: datetime | None = None
    etag: str | None = None
    commit_dates: list[datetime] = field(default_factory=list)


class FeedSourceAdapter(Protocol):
    name: str

    @property
    def budget_exhausted(self) -> bool:
        """True once the source's API budget is nearly spent for this run."""
        ...

    def staleness(self, repo: RepoRecord, now: datetime) -> bool:
        """Whether a source's content is old enough to flag its listings as stale."""
        ...

    def discover(self, state: CollectorState, *, refresh: bool, now: datetime) -> dict[str, RepoRecord]:
        """Every source this adapter knows about, keyed by full name, carrying prior state forward."""
        ...

    def fetch(self, repo: RepoRecord, *, force: bool) -> FetchResult:
        """Conditionally fetch one source's content."""
        ...

    def parse(self, content: str) -> ParseResult:
        """Rows out of the content. Pure and deterministic."""
        ...

    def describe(self, repo: RepoRecord, content: str, parse: ParseResult, now: datetime) -> RepoRecord:
        """Classification, category and role track for a source, from its content."""
        ...
