"""Lever Postings API (public; no auth). Docs: https://github.com/lever/postings-api

GET https://api.lever.co/v0/postings/{slug}?mode=json&skip=N&limit=M -> [...]
A missing site answers {"ok": false, "error": "Document not found"}.
apply_url = hostedUrl: jobs.lever.co/{slug}/{id}, the employer's hosted posting.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company
from ingest.http import PoliteClient

ATS = "lever"
API = "https://api.lever.co/v0/postings/{slug}"
PAGE = 100
MAX_PAGES = 50


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    postings: list[dict] = []
    for page in range(MAX_PAGES):
        resp = client.get(API.format(slug=company.slug), params={"mode": "json", "skip": page * PAGE, "limit": PAGE})
        if resp.status_code == 404:
            raise BoardNotFound(f"lever site {company.slug!r} not found")
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            raise BoardNotFound(f"lever site {company.slug!r}: {data.get('error', 'not found')}")
        postings.extend(data)
        if len(data) < PAGE:
            break
    return parse(postings, company)


def parse(postings: list[dict], company: Company) -> list[dict]:
    out = []
    for p in postings:
        cats = p.get("categories") or {}
        locations = cats.get("allLocations") or ([cats["location"]] if cats.get("location") else [])
        out.append({
            "external_id": str(p.get("id") or ""),
            "title": p.get("text"),
            "company": company.name,
            "location": " • ".join(locations),
            "description": "\n".join(x for x in (p.get("descriptionPlain"), p.get("additionalPlain")) if x),
            "apply_url": p.get("hostedUrl"),
            "posted_at": p.get("createdAt"),  # epoch ms; present in responses though not in the docs table
            "work_model": p.get("workplaceType"),
            "structured": {"salaryRange": p.get("salaryRange") or None, "country": p.get("country") or None,
                           "workplaceType": p.get("workplaceType") or None},
        })
    return out
