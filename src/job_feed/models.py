"""Strict Pydantic v2 models: catalog, parsed rows, canonical listings, collector state, v1 exports.

Every model forbids unknown fields, so a typo or a leaked field fails loudly instead of being
carried into the published feed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Classification = Literal["category_5col", "h1b_7col", "directory", "unrelated", "unsupported"]
ParserKind = Literal["category_5col", "h1b_7col", "none"]
HealthStatus = Literal["pending", "healthy", "stale", "degraded", "error", "non_feed"]
RoleTrack = Literal["internship", "new_grad", "experienced", "unknown"]
SponsorshipKind = Literal["explicit", "historical", "none_reported", "unknown"]
DatePrecision = Literal["day", "month_day_inferred", "unknown"]
IdKind = Literal["jobright", "url", "company_title_location"]

FEED_KINDS: tuple[str, ...] = ("category_5col", "h1b_7col")
SCHEMA_VERSION = "1.0"


def utc_now() -> datetime:
    """Current time in UTC, to the second, so serialized timestamps stay short and stable."""
    return datetime.now(UTC).replace(microsecond=0)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# ----- catalog -----

class MalformedSample(Strict):
    line: int
    reason: str
    text: str = Field(max_length=200)


class RepoRecord(Strict):
    """One repository under the org, whatever it turned out to be."""

    repo_id: int
    full_name: str
    name: str
    default_branch: str = "main"
    html_url: str
    description: str = ""
    archived: bool = False
    fork: bool = False
    license_spdx: str | None = None
    pushed_at: datetime | None = None
    classification: Classification = "unsupported"
    classification_reason: str = "not inspected yet"
    parser_kind: ParserKind = "none"
    category: str = "unknown"
    role_track: RoleTrack = "unknown"
    health_status: HealthStatus = "pending"
    is_stale: bool = False
    last_readme_commit_sha: str | None = None
    last_readme_commit_at: datetime | None = None
    readme_update_interval_hours: float | None = None  # median gap between recent README commits
    readme_commits_sampled: int = 0
    readme_etag: str | None = None
    reuse_status: str = "unknown"
    synced_pushed_at: datetime | None = None  # pushed_at as of the last successful README check
    last_synced_at: datetime | None = None
    last_classified_at: datetime | None = None
    last_error: str | None = None
    rows_parsed: int = 0
    malformed_row_count: int = 0
    malformed_samples: list[MalformedSample] = Field(default_factory=list, max_length=5)

    @property
    def is_feed(self) -> bool:
        return self.classification in FEED_KINDS


# ----- parser output -----

class RawRow(Strict):
    """One job row as written in a README table, before normalization."""

    company: str = "unknown"
    company_url: str | None = None
    title: str = "unknown"
    title_url: str | None = None
    link_url: str | None = None
    location: str = "unknown"
    locations: list[str] = Field(default_factory=list)
    work_model: str = "unknown"
    level: str = "unknown"
    sponsorship_raw: str | None = None
    date_raw: str = "unknown"
    table_index: int = 0
    line: int = 0

    @property
    def posting_url(self) -> str | None:
        return self.link_url or self.title_url


class ParseResult(Strict):
    parser_kind: ParserKind = "none"
    rows: list[RawRow] = Field(default_factory=list)
    tables_seen: int = 0
    job_tables: int = 0
    unsupported_headers: list[str] = Field(default_factory=list)
    malformed_row_count: int = 0
    malformed_samples: list[MalformedSample] = Field(default_factory=list)
    repaired_row_count: int = 0
    duplicate_row_count: int = 0
    link_count: int = 0


# ----- canonical listing -----

class SourceMembership(Strict):
    repo: str  # full_name
    category: str
    role_track: RoleTrack
    repo_url: str
    first_seen_in_source_at: datetime
    last_seen_in_source_at: datetime
    active_in_source: bool = True
    source_is_stale: bool = False


class Listing(Strict):
    id: str
    id_kind: IdKind
    jobright_id: str | None = None
    company: str
    title: str
    url: str | None = None
    location: str = "unknown"
    locations: list[str] = Field(default_factory=list)
    work_model: str = "unknown"
    level: str = "unknown"
    sponsorship: SponsorshipKind = "unknown"
    sponsorship_raw: str | None = None
    source_date_raw: str = "unknown"
    posted_date: str | None = None  # YYYY-MM-DD
    posted_date_precision: DatePrecision = "unknown"
    date_inferred: bool = False
    first_seen_at: datetime
    last_seen_at: datetime
    is_active_upstream: bool = True
    removed_from_source_at: datetime | None = None  # no longer listed upstream; NOT "job closed"
    is_baseline_record: bool = False
    sources: list[SourceMembership] = Field(default_factory=list)


# ----- collector state -----

class SourceSnapshot(Strict):
    """The last valid parse of one source, kept so a bad parse never wipes its listings."""

    commit_sha: str | None
    snapshot_at: datetime
    synced_at: datetime
    listing_ids: list[str]


class CollectorState(Strict):
    state_version: Literal["1"] = "1"
    org: str = "jobright-ai"
    org_etag: str | None = None
    catalog_refreshed_at: datetime | None = None
    repos: dict[str, RepoRecord] = Field(default_factory=dict)
    listings: dict[str, Listing] = Field(default_factory=dict)
    snapshots: dict[str, SourceSnapshot] = Field(default_factory=dict)


# ----- v1 export -----

class Counts(Strict):
    total_listings: int
    active_listings: int
    archived_listings: int
    recent_7d_listings: int
    sources_total: int
    sources_healthy: int
    sources_stale: int
    sources_degraded: int
    sources_non_feed: int


class FileEntry(Strict):
    name: str
    sha256: str
    count: int


class ManifestFiles(Strict):
    sources: FileEntry
    recent: FileEntry
    job_shards: list[FileEntry]


class Manifest(Strict):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    generated_at: datetime
    schedule_label: Literal["scheduled hourly (best-effort)"] = "scheduled hourly (best-effort)"
    stale_after_hours: int = 3
    is_baseline_run: bool
    content_hash: str
    counts: Counts
    files: ManifestFiles


class SourceExport(Strict):
    """A repo as published in sources.json (volatile per-run fields left out)."""

    repo_id: int
    full_name: str
    name: str
    html_url: str
    description: str
    default_branch: str
    archived: bool
    fork: bool
    license_spdx: str | None
    reuse_status: str
    classification: Classification
    classification_reason: str
    parser_kind: ParserKind
    category: str
    role_track: RoleTrack
    health_status: HealthStatus
    is_stale: bool
    pushed_at: datetime | None
    last_readme_commit_sha: str | None
    last_readme_commit_at: datetime | None
    readme_update_interval_hours: float | None
    rows_parsed: int
    malformed_row_count: int
    malformed_samples: list[MalformedSample]
    active_listings: int
    last_error: str | None
