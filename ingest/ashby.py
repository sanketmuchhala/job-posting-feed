"""Ashby public job posting API (no auth). Docs: https://developers.ashbyhq.com/docs/public-job-posting-api

GET https://api.ashbyhq.com/posting-api/job-board/{slug} -> {"jobs": [...]} (no pagination)
apply_url = jobUrl: jobs.ashbyhq.com/{slug}/{id}, "the Ashby hosted page for this job".
Jobs with isListed false are meant to be reachable only by direct link, so they are skipped.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company, NotModified
from ingest.http import PoliteClient

ATS = "ashby"
API = "https://api.ashbyhq.com/posting-api/job-board/{slug}"


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    resp = client.get(API.format(slug=company.slug), params={"includeCompensation": "true"}, conditional=True)
    if resp.status_code == 304:
        raise NotModified(f"ashby/{company.slug}")
    if resp.status_code == 404:
        raise BoardNotFound(f"ashby board {company.slug!r} not found")
    resp.raise_for_status()
    return parse(resp.json(), company)


def parse(payload: dict, company: Company) -> list[dict]:
    out = []
    for job in payload.get("jobs") or []:
        if job.get("isListed") is False:
            continue
        comp = job.get("compensation") or {}
        locations = [job.get("location") or ""] + [
            (s.get("location") if isinstance(s, dict) else str(s)) for s in job.get("secondaryLocations") or []]
        out.append({
            "external_id": str(job.get("id") or ""),
            "title": job.get("title"),
            "company": company.name,
            "location": " • ".join(x for x in locations if x),
            "description": job.get("descriptionPlain") or "",
            "apply_url": job.get("jobUrl"),
            "posted_at": job.get("publishedAt"),
            "work_model": job.get("workplaceType") or ("remote" if job.get("isRemote") else ""),
            "structured": {
                "compensation": {k: comp.get(k) for k in ("summaryComponents", "scrapeableCompensationSalarySummary")},
                "address": (job.get("address") or {}).get("postalAddress") or None,
                "workplaceType": job.get("workplaceType") or None,
                "isRemote": job.get("isRemote"),
            },
        })
    return out
