"""The common record every ATS worker produces, plus the text keys used for dedupe.

Schema: {external_id, ats, company_slug, title, company, location, description, apply_url,
         posted_at, fetched_at}. The validator decides apply_url_kind; work_model is optional.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ingest.url_validator import UrlKind, UrlRejected, classify_url, clean_url, owner_slug

MAX_TEXT = 300
MAX_DESCRIPTION = 20_000
WORK_MODELS = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On Site", "on-site": "On Site", "on site": "On Site"}


class RecordRejected(ValueError):
    pass


@dataclass(frozen=True)
class Job:
    external_id: str
    ats: str
    company_slug: str
    title: str
    company: str
    location: str
    description: str
    apply_url: str
    posted_at: str | None
    fetched_at: str
    apply_url_kind: UrlKind = "employer"
    work_model: str = ""
    keys: tuple[str, str, str] = field(default=("", "", ""), compare=False)  # normalized title, company, location
    structured: str = field(default="{}", compare=False)  # JSON: structured ATS fields used by enrichment


def iso_utc(value: datetime | str | int | float | None) -> str | None:
    """ISO-8601 UTC ending in Z. Numbers are epoch milliseconds (Lever)."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        if isinstance(value, int | float):
            value = datetime.fromtimestamp(value / 1000, tz=UTC)
        elif isinstance(value, str):
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr|section)\b[^>]*>", re.I)


def html_to_text(raw: str) -> str:
    """Plain text from HTML that may be entity-escaped (Greenhouse escapes its content)."""
    text = html.unescape(html.unescape(raw or ""))
    text = html.unescape(_TAG.sub("", _BLOCK.sub("\n", text)))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def clean_text(value: object, limit: int = MAX_TEXT) -> str:
    return " ".join(html.unescape(str(value or "")).split())[:limit]


def work_model(value: object, location: str = "") -> str:
    key = str(value or "").strip().lower()
    if key in WORK_MODELS:
        return WORK_MODELS[key]
    return "Remote" if re.search(r"\bremote\b", location, re.I) else ""


# ----- dedupe keys -----

_COMPANY_SUFFIX = re.compile(
    r"\b(?:inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|ag|sa|bv|lp|llp|group)\b\.?", re.I)
_ID_PARENS = re.compile(r"[\(\[][^\)\]]*\d[^\)\]]*[\)\]]")  # (R12345), [Req 77]
_ID_TAIL = re.compile(r"\s[-–|]\s*(?:req|job|r)?\s*#?\d{3,}\s*$", re.I)
_ABBREV = {"sr": "senior", "jr": "junior", "eng": "engineer", "mgr": "manager", "swe": "software engineer"}


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def norm_words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", _ascii(text).lower().replace("&", " and ")))


def norm_title(title: str) -> str:
    words = norm_words(_ID_TAIL.sub("", _ID_PARENS.sub(" ", title))).split()
    return " ".join(_ABBREV.get(w, w) for w in words)


def norm_company(company: str) -> str:
    return norm_words(_COMPANY_SUFFIX.sub(" ", _ascii(company)))


def norm_location(location: str) -> str:
    """First place in a list, without a trailing country: 'San Francisco, CA • NY' -> 'san francisco ca'."""
    first = re.split(r"\s*(?:•|;|\||/| or )\s*", location or "", maxsplit=1)[0]
    words = norm_words(first)
    for tail in (" united states of america", " united states", " usa", " us"):
        if words.endswith(tail):
            words = words[: -len(tail)]
    return words.strip()


def normalize(raw: dict, *, ats: str, company_slug: str, fetched_at: str) -> Job:
    """Validate and clean one worker record. Raises RecordRejected (the caller quarantines it)."""
    ext = clean_text(raw.get("external_id"), 200)
    title = clean_text(raw.get("title"))
    company = clean_text(raw.get("company"))
    if not ext or not title or not company:
        raise RecordRejected("missing external_id, title or company")
    try:
        url = clean_url(str(raw.get("apply_url") or ""))
        kind = classify_url(url, owner_slug(ats, company_slug))
    except UrlRejected as exc:
        raise RecordRejected(str(exc)) from exc
    location = clean_text(raw.get("location"))
    return Job(
        external_id=ext, ats=ats, company_slug=company_slug, title=title, company=company, location=location,
        description=str(raw.get("description") or "")[:MAX_DESCRIPTION], apply_url=url,
        posted_at=iso_utc(raw.get("posted_at")), fetched_at=fetched_at, apply_url_kind=kind,
        work_model=work_model(raw.get("work_model"), location),
        keys=(norm_title(title), norm_company(company), norm_location(location)),
        structured=_structured(raw.get("structured")),
    )


MAX_STRUCTURED = 8_000


def _structured(value: object) -> str:
    """Structured ATS fields (compensation, address, workplace type) as compact JSON. Untrusted data:
    only JSON-serializable mappings are kept, and oversized payloads are dropped rather than truncated."""
    if not isinstance(value, dict):
        return "{}"
    try:
        out = json.dumps({k: v for k, v in value.items() if v not in (None, "", [], {})}, sort_keys=True,
                         separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return "{}"
    return out if len(out) <= MAX_STRUCTURED else "{}"
