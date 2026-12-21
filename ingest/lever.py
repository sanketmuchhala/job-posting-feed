"""Lever Postings API (public; no auth). Docs: https://github.com/lever/postings-api

GET https://api.lever.co/v0/postings/{slug}?mode=json&skip=N&limit=M -> [...]
EU-hosted sites (the docs: "If you are in the EU, use api.eu.lever.co") are on https://api.eu.lever.co with
postings at jobs.eu.lever.co; the roster marks them with board_token "eu/{slug}" (Company.board == "eu").
A missing site answers {"ok": false, "error": "Document not found"}.
apply_url = hostedUrl: jobs.lever.co/{slug}/{id} (or jobs.eu.lever.co), the employer's hosted posting.
Both API hosts are read at most once a second (ingest.http.HOST_MIN_INTERVAL; robots.txt Crawl-delay 1).

Known glitch (2026): the API sometimes answers 200 with an HTML page even with mode=json. Every page's
Content-Type must be application/json; otherwise it is retried HTML_RETRIES times with backoff, then the
board fails closed for this run (UpstreamGlitch: its jobs are carried forward, none are closed).
Conditional GET is used only for boards that fit in one page (a 304 on page 1 says nothing about page 2).
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company, NotModified, UpstreamGlitch
from ingest.http import PoliteClient

ATS = "lever"
API = "https://api.lever.co/v0/postings/{slug}"
API_EU = "https://api.eu.lever.co/v0/postings/{slug}"
EU = "eu"


def api_url(company: Company) -> str:
    return (API_EU if company.board == EU else API).format(slug=company.slug)
PAGE = 100
MAX_PAGES = 50
HTML_RETRIES = 2


def _page(client: PoliteClient, company: Company, page: int):
    url, params = api_url(company), {"mode": "json", "skip": page * PAGE, "limit": PAGE}
    for attempt in range(HTML_RETRIES + 1):
        resp = client.get(url, params=params, conditional=page == 0)
        if resp.status_code in (304, 404) or resp.status_code >= 400:
            return resp, None
        if "application/json" in resp.headers.get("content-type", "").lower():
            return resp, resp.json()
        client.forget(url, params)
        if attempt < HTML_RETRIES:
            client.sleep(2.0 ** attempt)
    raise UpstreamGlitch(f"lever site {company.slug!r} answered non-JSON {HTML_RETRIES + 1} times")


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    postings: list[dict] = []
    for page in range(MAX_PAGES):
        resp, data = _page(client, company, page)
        if resp.status_code == 304:
            raise NotModified(f"lever/{company.slug}")
        if resp.status_code == 404:
            raise BoardNotFound(f"lever site {company.slug!r} not found")
        resp.raise_for_status()
        if isinstance(data, dict):
            raise BoardNotFound(f"lever site {company.slug!r}: {data.get('error', 'not found')}")
        if not isinstance(data, list):
            raise UpstreamGlitch(f"lever site {company.slug!r}: unexpected JSON shape")
        postings.extend(data)
        if len(data) < PAGE:
            break
    if len(postings) >= PAGE:  # more than one page: page 1 alone cannot vouch for the board
        client.forget(api_url(company), {"mode": "json", "skip": 0, "limit": PAGE})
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
