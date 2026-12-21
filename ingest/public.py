"""The public, agent-facing job record (blueprint field names), built from a stored job. No network.

Maps the pipeline's own classifications onto the blueprint vocabularies, without guessing:
  category     ai-ml | backend | frontend | fullstack | infra-devops | security | data | mobile | other
  seniority    intern | new_grad | junior | mid | senior | staff | principal | manager | director | None
               (None when the title gives no level, e.g. a plain "Software Engineer")
  compensation {min, max, currency, period, min_usd, max_usd, source: "ats" | "description"} or None
  visa         True (explicitly sponsors) | False (explicitly does not) | None (silent or conditional)
and strips each description to Markdown of at most JD_MAX characters without the boilerplate legal
footer (EEO statements, accommodation notices, E-Verify, privacy notices, recruiter-fraud warnings).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime

from ingest.lineage import OBSERVATIONAL_NOTE, days_open, staleness, stamp

CATEGORIES = ("ai-ml", "backend", "frontend", "fullstack", "infra-devops", "security", "data", "mobile", "other")
SENIORITIES = ("intern", "new_grad", "junior", "mid", "senior", "staff", "principal", "manager", "director")
JD_MAX = 4000
SUB_CATEGORY = {
    "frontend-engineer": "frontend", "web-developer": "frontend",
    "backend-engineer": "backend", "api-engineer": "backend", "distributed-systems-engineer": "backend",
    "systems-engineer": "backend", "systems-programmer": "backend", "integration-engineer": "backend",
    "full-stack-engineer": "fullstack",
    "ios-engineer": "mobile", "android-engineer": "mobile", "mobile-engineer": "mobile",
    "cross-platform-developer": "mobile",
    "developer-tools-engineer": "infra-devops",
}
TOP_CATEGORY = {"ai": "ai-ml", "data": "data", "database": "data", "cybersecurity": "security",
                "cloud-devops": "infra-devops"}
NEW_GRAD = re.compile(r"\b(new grad\w*|graduate|university|campus|early career|college|recent grad\w*|residency)\b",
                      re.I)
JUNIOR = re.compile(r"\b(junior|jr\.?|entry[- ]level|associate)\b", re.I)
ATS_SOURCES = ("ashby", "lever", "greenhouse", "recruitee", "pinpoint", "workday", "smartrecruiters")
# Paragraphs that are legal boilerplate rather than the job. Matched per paragraph, case-insensitively.
BOILERPLATE = re.compile(
    r"equal (employment )?opportunity|eeo\b|affirmative action|without regard to (race|age|sex)|"
    r"reasonable accommodations?|e-verify|pay transparency (nondiscrimination|policy)|"
    r"know your rights|privacy (notice|policy)|applicant privacy|recruit(ment|ing) (fraud|scams?)|"
    r"we (do not|don't|never) (ask|request) (for )?(payment|money)|protected veteran|disability status|"
    r"genetic information|fair chance (ordinance|act)|arrest (and|or) conviction|ccpa|gdpr", re.I)


def category(top: str | None, sub: str | None) -> str:
    if sub in SUB_CATEGORY:
        return SUB_CATEGORY[sub]
    return TOP_CATEGORY.get(top or "", "other")


def seniority(level: str | None, title: str) -> str | None:
    level = level or "unknown"
    if level == "intern":
        return "intern"
    if level == "entry":
        if NEW_GRAD.search(title or ""):
            return "new_grad"
        return "junior"
    if level in ("mid", "senior", "staff", "principal", "manager", "director"):
        return level
    if level == "executive":
        return "director"
    if level == "unknown" and JUNIOR.search(title or ""):
        return "junior"
    return None  # "lead" and "unknown": the title does not say a level we can name


def visa(status: str | None) -> bool | None:
    return {"yes": True, "no": False}.get(status or "")


def compensation(smin, smax, currency, period, source) -> dict | None:
    if smin is None and smax is None:
        return None
    src = "ats" if (source or "").startswith(ATS_SOURCES) or (source or "") == "ats" else "description"
    usd = (currency or "").upper() == "USD" and (period or "") == "year"
    return {"min": smin, "max": smax, "currency": currency, "period": period,
            "min_usd": int(smin) if usd and smin is not None else None,
            "max_usd": int(smax) if usd and smax is not None else None, "source": src}


TRUNCATED = "… (truncated; full posting at the apply link)"
_MIN_CUT = 200  # a cut paragraph shorter than this adds little; the note follows the previous paragraph instead


def _cut(text: str, room: int) -> str:
    """The longest head of text within room characters that ends at a sentence end, else at a word end."""
    head = text[:room]
    end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    if end >= room // 2:
        return head[:end + 1]
    space = head.rfind(" ")
    return (head[:space] if space > 0 else head).rstrip(" ,;:-")


def jd_markdown(description: str, limit: int = JD_MAX) -> str:
    """Plain-text description -> Markdown paragraphs and bullets, boilerplate footer removed, at most `limit`
    characters. A longer text ends at a sentence or word boundary followed by TRUNCATED; the result never
    exceeds the limit, and a description that is one long paragraph keeps its head instead of only the note."""
    paras: list[str] = []
    for line in (description or "").splitlines():
        line = line.strip()
        if not line or BOILERPLATE.search(line):
            continue
        if re.match(r"^[•·▪◦*-]\s*", line):
            line = "- " + re.sub(r"^[•·▪◦*-]\s*", "", line)
        paras.append(line)
    full = "\n\n".join(paras)
    if len(full) <= limit:
        return full
    budget = limit - len("\n\n" + TRUNCATED)  # room for the text before the note
    out: list[str] = []
    used = 0  # len("\n\n".join(out))
    for p in paras:
        sep = 2 if out else 0
        if used + sep + len(p) <= budget:
            out.append(p)
            used += sep + len(p)
            continue
        room = budget - used - sep
        if room >= _MIN_CUT or not out:
            out.append(_cut(p, room))
        break
    return "\n\n".join([*out, TRUNCATED])


def shard_path(canonical_id: str) -> str:
    """v1/jobs/{bucket}/{hash}.json: 256 buckets keep each directory small."""
    h = hashlib.sha256(canonical_id.encode()).hexdigest()
    return f"v1/jobs/{h[:2]}/{h[2:18]}.json"


def canonical_id(ats: str, company_slug: str, external_id: str) -> str:
    return f"{ats}:{company_slug}:{external_id}"


def record(row: dict, now: datetime, sector: str = "other") -> dict:
    """The blueprint's job record for one stored job (row keys are jobs table column names)."""
    days = days_open(row.get("posted_at"), row.get("first_seen_at"), now)
    reposts = int(row.get("repost_count_90d") or 0)
    first_seen = min(x for x in (row.get("posted_at"), row.get("first_seen_at")) if x) if (
        row.get("posted_at") or row.get("first_seen_at")) else None
    return {
        "canonical_id": canonical_id(row["ats"], row["company_slug"], row["external_id"]),
        "lineage_id": row.get("lineage_id"),
        "company": row["company"],
        "company_slug": row["company_slug"],
        "title": row["title"],
        "ats_provider": row["ats"],
        "apply_url": row["apply_url"],
        "direct_ats_verified": True,  # every stored URL passed the gate at ingest and again at export
        "location": row.get("location") or "",
        "country": row.get("country"),
        "work_model": row.get("work_mode") if row.get("work_mode") in ("remote", "hybrid", "onsite") else None,
        "seniority": seniority(row.get("seniority"), row["title"]),
        "category": category(row.get("category"), row.get("subcategory")),
        "sector": sector,
        "compensation": compensation(row.get("salary_min"), row.get("salary_max"), row.get("salary_currency"),
                                     row.get("salary_period"), row.get("salary_source")),
        "visa_sponsorship": visa(row.get("visa_sponsorship")),
        "stack_tags": _json_list(row.get("stack_tags")),
        "ai_coding_tools": _json_list(row.get("ai_coding_tools")),
        "liveness": {
            "status": "open" if row.get("status", "active") == "active" else "closed",
            "first_seen_at": first_seen,
            "last_verified_at": row.get("last_seen_at"),
            "days_open": days,
            "repost_count_90d": reposts,
            "staleness_tier": staleness(days, reposts),
        },
    }


def _json_list(value) -> list[str]:
    try:
        out = json.loads(value or "[]")
    except ValueError:
        return []
    return [str(x) for x in out] if isinstance(out, list) else []


__all__ = ["OBSERVATIONAL_NOTE", "TRUNCATED", "record", "jd_markdown", "shard_path", "stamp"]
