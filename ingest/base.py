"""Shared pieces for the ATS workers."""

from __future__ import annotations

from dataclasses import dataclass


class BoardNotFound(LookupError):
    """The company has no public board under this slug."""


class NotModified(Exception):  # noqa: N818 (a signal, not an error)
    """The board answered 304: nothing changed since the last successful fetch."""


class UpstreamGlitch(ValueError):
    """The ATS answered 200 with something that is not the documented JSON (e.g. Lever's HTML glitch).
    Treated like a failed fetch: the board's jobs are carried forward, none are closed."""


@dataclass(frozen=True)
class Company:
    ats: str
    slug: str
    name: str
    industry: str = ""
    max_jobs: int = 0  # 0: no cap. SmartRecruiters needs one detail call per new posting.
    board: str = ""  # Workday: "{wdN}/{site}", e.g. "wd5/NVIDIAExternalCareerSite" (slug is the tenant); Lever: "eu"
    tier: str = "A"  # A: polled every run; B: polled when the shard matches (ingest.roster.due)
    sector: str = "other"
    key: str = ""  # company_slug in data/companies.csv (unique per row); empty for YAML-configured boards
