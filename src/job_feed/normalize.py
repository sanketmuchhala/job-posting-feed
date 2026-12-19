"""Deterministic normalization: URLs, IDs, dates, sponsorship and locations. No network, no guessing."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from job_feed.models import DatePrecision, IdKind, SponsorshipKind

UNKNOWN = "unknown"

# Query parameters that only track where a click came from.
TRACKING_PARAMS = {"ref", "source", "fbclid", "gclid", "gh_src", "trk", "src", "referrer", "mc_cid", "mc_eid"}
# Query parameters that identify the posting itself and must survive canonicalization.
ID_PARAMS = {"gh_jid", "jobid", "jid", "req", "id", "job", "jobreqid", "lever-source"}

_JOBRIGHT_ID = re.compile(r"jobright\.ai/jobs/(?:info/)?([0-9a-f]{16,40})(?:[/?#]|$)", re.I)


def canonical_url(url: str | None) -> str | None:
    """Lowercase scheme and host, drop the fragment and tracking parameters, sort what is left."""
    if not url:
        return None
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host:
        return None
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"
    query = []
    for k, v in parse_qsl(parts.query, keep_blank_values=False):
        key = k.lower()
        if key in ID_PARAMS or not (key.startswith("utm_") or key in TRACKING_PARAMS):
            query.append((k, v))
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(sorted(query)), ""))


def jobright_id(url: str | None) -> str | None:
    if not url:
        return None
    m = _JOBRIGHT_ID.search(url)
    return m.group(1).lower() if m else None


def norm_text(s: str | None) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold()
    s = re.sub(r"[^\w]+", " ", s)
    return " ".join(s.split())


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:32]


def listing_id(posting_url: str | None, company: str, title: str, location: str) -> tuple[str, IdKind, str | None]:
    """Jobright job ID first, then the canonical posting URL, then company|title|location."""
    jid = jobright_id(posting_url)
    if jid:
        return f"jr:{jid}", "jobright", jid
    canon = canonical_url(posting_url)
    if canon:
        return f"url:{_sha(canon)}", "url", None
    key = "|".join((norm_text(company), norm_text(title), norm_text(location)))
    return f"cti:{_sha(key)}", "company_title_location", None


# ----- dates -----

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_MON_DAY = re.compile(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?$")
_SLASH = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


_FULL_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
                "october", "november", "december")


def _month(name: str) -> int | None:
    """Three-letter, 'Sept' or full month name; anything else is not a month."""
    n = name.lower()
    if n in _FULL_MONTHS:
        return _FULL_MONTHS.index(n) + 1
    if len(n) == 3 or n == "sept":
        return _MONTHS.get(n[:3])
    return None


def parse_date(raw: str | None, reference: datetime) -> tuple[str | None, DatePrecision, bool]:
    """Return (YYYY-MM-DD | None, precision, inferred).

    A month-day date with no year takes the most recent such date on or before `reference`
    (the README commit time). The year is never taken from a repository name.
    """
    text = " ".join((raw or "").replace("\xa0", " ").split())
    if not text or text.lower() == UNKNOWN:
        return None, "unknown", False
    try:
        if m := _ISO.match(text):
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat(), "day", False
        if m := _SLASH.match(text):
            return date(int(m[3]), int(m[1]), int(m[2])).isoformat(), "day", False
        if m := _MON_DAY.match(text):
            month = _month(m[1])
            if month is None:
                return None, "unknown", False
            day = int(m[2])
            if m[3]:
                return date(int(m[3]), month, day).isoformat(), "day", False
            ref = reference.date()
            for year in (ref.year, ref.year - 1):
                try:
                    d = date(year, month, day)
                except ValueError:  # Feb 29 in a non-leap year
                    continue
                if d <= ref:
                    return d.isoformat(), "month_day_inferred", True
    except ValueError:
        pass
    return None, "unknown", False


# ----- sponsorship -----

_EXPLICIT = re.compile(r"🏅|✅|\bexplicit|\byes\b|\bsponsors?\b|\bsponsorship available", re.I)
_NONE = re.compile(r"❌|🚫|\bno\b|\bnot\b|\bnone\b|\bwithout\b", re.I)


def sponsorship(raw: str | None) -> SponsorshipKind:
    """Map an H1B cell to explicit / historical / none_reported / unknown.

    In the H1B table format every row is a sponsoring employer. Per the repo's legend, 🏅 marks jobs whose
    description explicitly states sponsorship, and 🥈 (or an empty cell) means the company sponsored this
    kind of role in the past three years (historical), which is not a promise for this job.
    `raw` is None for tables with no sponsorship column at all, which says nothing either way.
    """
    if raw is None:
        return "unknown"
    text = raw.strip()
    if not text or text.lower() == UNKNOWN:
        return "historical"
    if "🥈" in text:  # legend: "The company has sponsored positions of this category in the past three years."
        return "historical"
    if _NONE.search(text) and not _EXPLICIT.search(text):
        return "none_reported"
    if _EXPLICIT.search(text):
        return "explicit"
    if re.search(r"histor|past|previous", text, re.I):
        return "historical"
    return "unknown"


SPONSORSHIP_RANK = {"explicit": 3, "historical": 2, "none_reported": 1, "unknown": 0}


# ----- locations -----

def split_locations(location: str) -> list[str]:
    parts = re.split(r"\s*(?:;|<br\s*/?>|\s\|\s|\n)\s*", location or "")
    out = [p.strip(" ,") for p in parts if p.strip(" ,") and p.strip().lower() != UNKNOWN]
    return list(dict.fromkeys(out))
