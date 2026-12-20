"""Collapse records that describe the same real-world job.

1. Exact: one job per (ats, external_id); the latest fetch wins.
2. Cross-ATS fuzzy: same normalized company, compatible location, and titles at least
   TITLE_MATCH similar (token-order insensitive).

Each group keeps one primary record: an employer-domain apply_url beats an ATS-hosted one,
then a record with a description, then the earliest posting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

from ingest.normalize import Job
from ingest.url_validator import URL_RANK

TITLE_MATCH = 0.9
ATS_ORDER = {"greenhouse": 0, "lever": 1, "ashby": 2, "smartrecruiters": 3}


def title_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    sa, sb = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
    return max(SequenceMatcher(None, a, b).ratio(), SequenceMatcher(None, sa, sb).ratio())


def locations_compatible(a: str, b: str) -> bool:
    if not a or not b or a == b:
        return True
    remote = {"remote", "anywhere", "worldwide"}
    if a in remote or b in remote:
        return a in remote and b in remote
    return a.startswith(b) or b.startswith(a)


def same_job(a: tuple[str, str, str], b: tuple[str, str, str]) -> bool:
    return (
        bool(a[1]) and a[1] == b[1] and locations_compatible(a[2], b[2]) and title_similarity(a[0], b[0]) >= TITLE_MATCH
    )


def preference(job: Job) -> tuple:
    """Sort key; the smallest is preferred."""
    return (
        -URL_RANK[job.apply_url_kind],
        0 if job.description else 1,
        job.posted_at or "9999",
        ATS_ORDER.get(job.ats, 9),
        job.ats,
        job.external_id,
    )


@dataclass
class Group:
    members: list[Job] = field(default_factory=list)

    @property
    def primary(self) -> Job:
        return min(self.members, key=preference)


def dedupe(jobs: list[Job]) -> list[Group]:
    latest: dict[tuple[str, str], Job] = {}
    for job in jobs:
        key = (job.ats, job.external_id)
        if key not in latest or job.fetched_at >= latest[key].fetched_at:
            latest[key] = job
    groups: list[Group] = []
    by_company: dict[str, list[Group]] = {}
    for job in sorted(latest.values(), key=preference):
        bucket = by_company.setdefault(job.keys[1], [])
        for group in bucket:
            # Two postings from the same board are distinct jobs even with similar titles;
            # fuzzy merging is for the same job listed on two different ATS boards.
            if all(m.ats != job.ats for m in group.members) and any(same_job(job.keys, m.keys) for m in group.members):
                group.members.append(job)
                break
        else:
            group = Group([job])
            bucket.append(group)
            groups.append(group)
    return groups
