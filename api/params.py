"""Validate /api/jobs query parameters. Only the parameters below are accepted; anything else is a 400.

Multi-select groups accept repeated keys and/or commas (?work_mode=remote&work_mode=hybrid or
?work_mode=remote,hybrid). Within a group values are OR'ed; groups are AND'ed.

  q               full-text search, up to 200 characters
  category        taxonomy category slugs                     (multi)
  subcategory     taxonomy subcategory slugs                  (multi)
  seniority       intern entry mid senior staff principal lead manager director executive unknown (multi)
  work_mode       remote hybrid onsite unknown                (multi)
  country         ISO 3166-1 alpha-2 codes, e.g. US GB        (multi)
  remote_scope    e.g. US, EMEA, global, unspecified          (multi)
  company         company board slugs, e.g. stripe            (multi)
  city            city names as parsed from locations, case-insensitive, e.g. New York (multi)
  ats             greenhouse lever ashby workday              (multi)
  visa            yes no conditional unknown                  (multi)
  status          classified uncategorized non_cs pending all (default classified: CS roles only)
  posted_within   7, 7d (days) or 24h (hours); 1 hour .. 365 days
  salary_min      number; needs salary_currency and salary_period (currencies are never converted)
  salary_max      number; same rule. Range-overlap semantics: a job with pay range [lo, hi] matches
                  [salary_min, salary_max] when hi >= salary_min and lo <= salary_max (a single figure is lo = hi)
  salary_currency ISO 4217 code, e.g. USD
  salary_period   year month week day hour
  has_salary      true / false
  hide_stalled    true: leave out roles observed open > 60 days or reposted >= 3 times in 90 days
  sort            relevance (default when q is set) newest (default otherwise) oldest company
                  salary_desc salary_asc (salary sorts need salary_currency and salary_period)
  page            >= 1 (default 1)
  page_size       1..100 (default 25)

Aliases accepted for the spellings used in the original brief (the canonical names above are preferred):
  remote=true -> work_mode=remote; remote=false -> work_mode=hybrid,onsite
  visa_sponsorship -> visa; currency -> salary_currency
  seniority=new-grad|new_grad|entry-level|junior -> entry; internship -> intern
  salary_period=annual|yearly -> year, hourly -> hour, monthly -> month, weekly -> week, daily -> day
  work_mode=on-site|on_site -> onsite
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl

from ingest.enrich.salary import PERIODS
from ingest.enrich.seniority import LEVELS
from ingest.taxonomy import Taxonomy, load

MULTI = ("category", "subcategory", "seniority", "work_mode", "country", "remote_scope", "company", "ats", "visa",
         "city")
SINGLE = ("q", "status", "posted_within", "salary_min", "salary_max", "salary_currency", "salary_period",
          "has_salary", "hide_stalled", "sort", "page", "page_size", "remote")
KEY_ALIASES = {"visa_sponsorship": "visa", "currency": "salary_currency"}
VALUE_ALIASES = {
    "seniority": {"new-grad": "entry", "new_grad": "entry", "newgrad": "entry", "entry-level": "entry",
                  "entry_level": "entry", "junior": "entry", "internship": "intern"},
    "work_mode": {"on-site": "onsite", "on_site": "onsite"},
    "salary_period": {"annual": "year", "annually": "year", "yearly": "year", "hourly": "hour", "monthly": "month",
                      "weekly": "week", "daily": "day"},
}
ALLOWED = set(MULTI) | set(SINGLE) | set(KEY_ALIASES)
SORTS = ("relevance", "newest", "oldest", "company", "salary_desc", "salary_asc")
STATUSES = ("classified", "uncategorized", "non_cs", "pending", "all")
WORK_MODES = ("remote", "hybrid", "onsite", "unknown")
VISA = ("yes", "no", "conditional", "unknown")
ATS = ("greenhouse", "lever", "ashby", "workday")
MAX_VALUES = 50
MAX_PAGE_SIZE = 100


class ParamError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class Params:
    q: str = ""
    filters: dict[str, list[str]] = field(default_factory=dict)
    status: str = "classified"
    posted_within_hours: int | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    has_salary: bool | None = None
    hide_stalled: bool = False
    sort: str = "newest"
    page: int = 1
    page_size: int = 25


def _int(name: str, raw: str, lo: int, hi: int, errors: list[str]) -> int | None:
    if not re.fullmatch(r"\d{1,6}", raw or ""):
        errors.append(f"{name} must be an integer between {lo} and {hi}")
        return None
    v = int(raw)
    if not lo <= v <= hi:
        errors.append(f"{name} must be between {lo} and {hi}")
        return None
    return v


def parse(query_string: str, tax: Taxonomy | None = None) -> Params:
    tax = tax or load()
    errors: list[str] = []
    multi: dict[str, list[str]] = {}
    single: dict[str, str] = {}
    try:
        pairs = parse_qsl(query_string or "", keep_blank_values=True, strict_parsing=False, max_num_fields=200)
    except ValueError:
        raise ParamError(["too many query parameters"]) from None
    for key, value in pairs:
        if key not in ALLOWED:
            errors.append(f"unknown parameter {key!r}")
            continue
        key = KEY_ALIASES.get(key, key)
        if key in VALUE_ALIASES:
            value = ",".join(VALUE_ALIASES[key].get(v.strip().lower(), v.strip()) for v in value.split(","))
        if key in MULTI:
            vals = [v.strip() for v in value.split(",") if v.strip()]
            multi.setdefault(key, [])
            multi[key] += vals
        else:
            if key in single:
                errors.append(f"{key} may appear only once")
            single[key] = value.strip()

    allowed = {
        "category": set(tax.categories), "subcategory": set(tax.subcategories), "seniority": set(LEVELS),
        "work_mode": set(WORK_MODES), "visa": set(VISA), "ats": set(ATS),
    }
    filters: dict[str, list[str]] = {}
    for key, vals in multi.items():
        if len(vals) > MAX_VALUES:
            errors.append(f"{key}: at most {MAX_VALUES} values")
            continue
        out = []
        for v in vals:
            if key == "country":
                v = v.upper()
                if not re.fullmatch(r"[A-Z]{2}", v):
                    errors.append(f"country {v!r} must be a 2-letter ISO code")
                    continue
            elif key == "company":
                v = v.lower()
                if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,99}", v):
                    errors.append(f"company {v!r} is not a valid board slug")
                    continue
            elif key == "city":
                v = " ".join(v.split())
                if not re.fullmatch(r"[^\W\d_][\w .'-]{0,59}", v):
                    errors.append(f"city {v!r} is not valid")
                    continue
            elif key == "remote_scope":
                if not re.fullmatch(r"[A-Za-z&]{2,20}", v):
                    errors.append(f"remote_scope {v!r} is not valid")
                    continue
                v = v.upper() if len(v) == 2 else v
            elif v not in allowed[key]:
                errors.append(f"{key} {v!r} is not one of the allowed values")
                continue
            if v not in out:
                out.append(v)
        if out:
            filters[key] = out

    p = Params(filters=filters)
    q = single.get("q", "")
    if len(q) > 200:
        errors.append("q must be at most 200 characters")
    p.q = q[:200]
    if "status" in single:
        if single["status"] not in STATUSES:
            errors.append(f"status must be one of {', '.join(STATUSES)}")
        else:
            p.status = single["status"]
    if "remote" in single:
        r = single["remote"].lower()
        if r not in ("true", "false", "1", "0"):
            errors.append("remote must be true or false")
        else:
            modes = ["remote"] if r in ("true", "1") else ["hybrid", "onsite"]
            if "work_mode" in filters and set(filters["work_mode"]) != set(modes):
                errors.append("remote conflicts with work_mode; use one of them")
            filters["work_mode"] = modes
    if "posted_within" in single:
        m = re.fullmatch(r"(\d{1,4})([dh]?)", single["posted_within"].lower())
        hours = (int(m.group(1)) * (1 if m.group(2) == "h" else 24)) if m else None
        if hours is None or not 1 <= hours <= 365 * 24:
            errors.append("posted_within must be days (7 or 7d) or hours (24h), between 1 hour and 365 days")
        else:
            p.posted_within_hours = hours
    if "page" in single:
        p.page = _int("page", single["page"], 1, 100000, errors) or 1
    if "page_size" in single:
        p.page_size = _int("page_size", single["page_size"], 1, MAX_PAGE_SIZE, errors) or 25
    if "salary_currency" in single:
        cur = single["salary_currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", cur):
            errors.append("salary_currency must be a 3-letter ISO 4217 code")
        p.salary_currency = cur
    if "salary_period" in single:
        if single["salary_period"] not in PERIODS or single["salary_period"] == "unknown":
            errors.append("salary_period must be one of year, month, week, day, hour")
        p.salary_period = single["salary_period"]
    for name in ("salary_min", "salary_max"):
        if name not in single:
            continue
        try:
            value = float(single[name])
            if not 0 <= value <= 100_000_000:
                raise ValueError
            setattr(p, name, value)
        except ValueError:
            errors.append(f"{name} must be a non-negative number")
        if not (p.salary_currency and p.salary_period):
            errors.append(f"{name} needs salary_currency and salary_period (amounts are never converted)")
    if p.salary_min is not None and p.salary_max is not None and p.salary_min > p.salary_max:
        errors.append("salary_min must not exceed salary_max")
    if "has_salary" in single:
        v = single["has_salary"].lower()
        if v not in ("true", "false", "1", "0"):
            errors.append("has_salary must be true or false")
        p.has_salary = v in ("true", "1")
    if "hide_stalled" in single:
        v = single["hide_stalled"].lower()
        if v not in ("true", "false", "1", "0"):
            errors.append("hide_stalled must be true or false")
        p.hide_stalled = v in ("true", "1")
    if "sort" in single:
        if single["sort"] not in SORTS:
            errors.append(f"sort must be one of {', '.join(SORTS)}")
        else:
            p.sort = single["sort"]
    else:
        p.sort = "relevance" if p.q.strip() else "newest"
    if p.sort == "relevance" and not p.q.strip():
        errors.append("sort=relevance needs q")
    if p.sort.startswith("salary_") and not (p.salary_currency and p.salary_period):
        errors.append("salary sorts need salary_currency and salary_period (amounts in different currencies or "
                      "periods are not comparable)")
    if errors:
        raise ParamError(errors)
    return p
