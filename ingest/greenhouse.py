"""Greenhouse Job Board API (public; GET needs no auth). Docs: https://docs.greenhouse.io/job-board.html

GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true -> {"jobs": [...]}
(no pagination; pay_transparency adds pay_input_ranges where the employer publishes them)
apply_url = absolute_url: the employer's careers page or boards.greenhouse.io/{slug}/jobs/{id}.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company
from ingest.http import PoliteClient
from ingest.normalize import html_to_text

ATS = "greenhouse"
API = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    resp = client.get(API.format(slug=company.slug), params={"content": "true", "pay_transparency": "true"})
    if resp.status_code == 404:
        raise BoardNotFound(f"greenhouse board {company.slug!r} not found")
    resp.raise_for_status()
    return parse(resp.json(), company)


def parse(payload: dict, company: Company) -> list[dict]:
    out = []
    for job in payload.get("jobs") or []:
        out.append({
            "external_id": str(job.get("id") or ""),
            "title": job.get("title"),
            "company": company.name or job.get("company_name") or "",
            "location": (job.get("location") or {}).get("name") or "",
            "description": html_to_text(job.get("content") or ""),
            "apply_url": job.get("absolute_url"),
            "posted_at": job.get("first_published") or job.get("updated_at"),
            "structured": {"pay_input_ranges": [
                {k: r.get(k) for k in ("min_cents", "max_cents", "currency_type", "title")}
                for r in (job.get("pay_input_ranges") or []) if isinstance(r, dict)]},
        })
    return out
