"""Recruitee careers-site API (public, no auth). Docs: https://docs.recruitee.com/reference/offers

GET https://{slug}.recruitee.com/api/offers/ -> {"offers": [...]} (published offers, no pagination)
robots.txt of {slug}.recruitee.com is honoured (it disallows only /v/). Fields kept: id, title,
careers_url (the employer's own posting page: {slug}.recruitee.com/o/... or the company's career domain),
location, description + requirements (HTML), remote / hybrid / on_site, salary, published_at.
Recruiter mailbox addresses and application questions in the payload are never stored.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company, NotModified, UpstreamGlitch
from ingest.http import PoliteClient
from ingest.normalize import html_to_text

ATS = "recruitee"
API = "https://{slug}.recruitee.com/api/offers/"


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    resp = client.get(API.format(slug=company.slug), conditional=True)
    if resp.status_code == 304:
        raise NotModified(f"recruitee/{company.slug}")
    if resp.status_code == 404:
        raise BoardNotFound(f"recruitee site {company.slug!r} not found")
    resp.raise_for_status()
    if "application/json" not in resp.headers.get("content-type", "").lower():
        raise UpstreamGlitch(f"recruitee site {company.slug!r} answered non-JSON")
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
        raise UpstreamGlitch(f"recruitee site {company.slug!r}: unexpected JSON shape")
    return parse(data, company)


def _work_model(o: dict) -> str:
    if o.get("remote"):
        return "remote"
    if o.get("hybrid"):
        return "hybrid"
    if o.get("on_site"):
        return "onsite"
    return ""


def _iso(value: object) -> str | None:
    """Recruitee writes "2026-12-18 18:38:39 UTC"; normalize() expects ISO 8601."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith(" UTC"):
        text = text[:-4].replace(" ", "T", 1) + "Z"
    return text


def parse(payload: dict, company: Company) -> list[dict]:
    out = []
    for o in payload.get("offers") or []:
        if o.get("status") not in (None, "published"):
            continue
        salary = o.get("salary") or {}
        description = "\n".join(html_to_text(o.get(k) or "") for k in ("description", "requirements") if o.get(k))
        locations = [str(loc.get("name") or "") for loc in o.get("locations") or [] if isinstance(loc, dict)]
        out.append({
            "external_id": str(o.get("id") or ""),
            "title": o.get("title"),
            "company": company.name,
            "location": o.get("location") or " • ".join(x for x in locations if x),
            "description": description,
            "apply_url": o.get("careers_url"),
            "posted_at": _iso(o.get("published_at") or o.get("created_at")),
            "work_model": _work_model(o),
            "structured": {
                "workplaceType": _work_model(o) or None,
                "country": o.get("country_code") or None,
                "salary_range": ({"min": salary.get("min"), "max": salary.get("max"),
                                  "currency": salary.get("currency"), "period": salary.get("period"),
                                  "source": "recruitee_salary"} if salary.get("min") or salary.get("max") else None),
                "department": o.get("department") or None,
            },
        })
    return out
