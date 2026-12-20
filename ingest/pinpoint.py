"""Pinpoint careers-site JSON feed (public, no auth). Docs: https://developers.pinpointhq.com/docs/job-board-api

GET https://{slug}.pinpointhq.com/postings.json -> {"data": [...]} (open postings, no pagination)
robots.txt of {slug}.pinpointhq.com is honoured (it allows /postings.json). The feed has no posting date,
so posted_at stays empty and the board's age comes from first_seen_at. apply_url is the posting page on
{slug}.pinpointhq.com. Compensation is kept only when compensation_visible is true.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company, NotModified, UpstreamGlitch
from ingest.http import PoliteClient
from ingest.normalize import html_to_text

ATS = "pinpoint"
API = "https://{slug}.pinpointhq.com/postings.json"


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    resp = client.get(API.format(slug=company.slug), conditional=True)
    if resp.status_code == 304:
        raise NotModified(f"pinpoint/{company.slug}")
    if resp.status_code == 404:
        raise BoardNotFound(f"pinpoint site {company.slug!r} not found")
    resp.raise_for_status()
    if "application/json" not in resp.headers.get("content-type", "").lower():
        raise UpstreamGlitch(f"pinpoint site {company.slug!r} answered non-JSON")
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise UpstreamGlitch(f"pinpoint site {company.slug!r}: unexpected JSON shape")
    return parse(data, company)


def parse(payload: dict, company: Company) -> list[dict]:
    out = []
    for p in payload.get("data") or []:
        loc = p.get("location") or {}
        location = loc.get("name") if isinstance(loc, dict) else str(loc or "")
        visible = p.get("compensation_visible") is True
        out.append({
            "external_id": str(p.get("id") or ""),
            "title": p.get("title"),
            "company": company.name,
            "location": location or "",
            "description": html_to_text(p.get("description") or ""),
            "apply_url": p.get("url"),
            "posted_at": None,
            "work_model": p.get("workplace_type") or "",
            "structured": {
                "workplaceType": p.get("workplace_type") or None,
                "salary_range": ({"min": p.get("compensation_minimum"), "max": p.get("compensation_maximum"),
                                  "currency": p.get("compensation_currency"),
                                  "period": p.get("compensation_frequency"), "source": "pinpoint_compensation"}
                                 if visible else None),
                "employment_type": p.get("employment_type") or None,
            },
        })
    return out
