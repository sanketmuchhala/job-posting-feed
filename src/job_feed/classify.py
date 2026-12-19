"""Classify a repository by what its README contains, not by its name."""

from __future__ import annotations

import re
from dataclasses import dataclass

from job_feed.models import Classification, ParseResult, ParserKind, RoleTrack

_JOB_WORDS = re.compile(r"\b(intern(ship)?s?|new[\s-]?grad|jobs?|careers?|hiring|openings?|positions?)\b", re.I)
_H1 = re.compile(r"^\s{0,3}#\s+(.+?)\s*#*\s*$", re.M)


@dataclass(frozen=True)
class Verdict:
    classification: Classification
    parser_kind: ParserKind
    reason: str


def classify(parse: ParseResult, description: str, fork: bool) -> Verdict:
    """Job tables decide it; without them, outbound job links make a directory, else unrelated."""
    if parse.job_tables:
        return Verdict(parse.parser_kind, parse.parser_kind,  # type: ignore[arg-type]
                       f"{parse.job_tables} job table(s) with a {parse.parser_kind} header")
    if parse.unsupported_headers:
        return Verdict("unsupported", "none", f"unrecognized job table header: {parse.unsupported_headers[0]}")
    if fork:
        return Verdict("unrelated", "none", "fork with no job tables")
    if parse.link_count >= 3 and _JOB_WORDS.search(description or ""):
        return Verdict("directory", "none", f"no job tables; {parse.link_count} outbound links (index repo)")
    return Verdict("unrelated", "none", "no job tables and no job-list content")


def role_track(*texts: str) -> RoleTrack:
    """From the description and README title. A year in a repo name is never a signal."""
    blob = " ".join(t for t in texts if t).lower()
    if re.search(r"\bintern(ship)?s?\b", blob):
        return "internship"
    if re.search(r"new[\s-]?grad|entry[\s-]level|graduate", blob):
        return "new_grad"
    if re.search(r"\b(experienced|senior|mid[\s-]level)\b", blob):
        return "experienced"
    return "unknown"


def category(description: str, readme: str, repo_name: str) -> str:
    """'Collection of 2026 internships in Accounting and Finance!' -> 'Accounting and Finance'."""
    for text in (description or "", _title(readme)):
        if m := re.search(r"\bin\s+([A-Z][\w &/,+-]*?)\s*(?:!|\.|$|\bby\b)", text):
            name = m[1].strip(" ,-")
            if name and name.lower() not in ("the", "united states"):
                return name
    # Repo name as metadata: drop the year and the track words, keep the field.
    parts = [p for p in re.split(r"[-_]", repo_name)
             if p and not p.isdigit() and p.lower() not in ("internship", "new", "grad", "jobs", "daily")]
    return " ".join(parts) or "unknown"


def _title(readme: str) -> str:
    m = _H1.search(readme or "")
    return re.sub(r"[\[\]()*_`]", "", m[1]) if m else ""


def readme_title(readme: str) -> str:
    return _title(readme)
