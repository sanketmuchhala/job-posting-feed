"""SmartRecruiters Posting API (public postings need no auth).
Docs: https://developers.smartrecruiters.com/docs/posting-api

GET https://api.smartrecruiters.com/v1/companies/{slug}/postings?destination=PUBLIC&limit=100&offset=N
    -> {"totalFound", "content": [...]}. The list has no URL or description, so each posting not seen
    before needs GET .../postings/{id}, which carries postingUrl (jobs.smartrecruiters.com/{slug}/{id}-...)
    and the job ad sections. Postings already stored reuse their stored postingUrl (no detail call),
    and Company.max_jobs caps how many postings are taken per company.
"""

from __future__ import annotations

from ingest.base import BoardNotFound, Company
from ingest.http import PoliteClient
from ingest.normalize import html_to_text

ATS = "smartrecruiters"
API = "https://api.smartrecruiters.com/v1/companies/{slug}/postings"
PAGE = 100
DEFAULT_MAX = 200


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    known = known or {}
    cap = company.max_jobs or DEFAULT_MAX
    items: list[dict] = []
    offset = 0
    while len(items) < cap:
        resp = client.get(API.format(slug=company.slug),
                          params={"destination": "PUBLIC", "limit": PAGE, "offset": offset})
        if resp.status_code == 404:
            raise BoardNotFound(f"smartrecruiters company {company.slug!r} not found")
        resp.raise_for_status()
        data = resp.json()
        batch = data.get("content") or []
        items.extend(batch)
        offset += len(batch)
        if not batch or offset >= int(data.get("totalFound") or 0):
            break
    items.sort(key=lambda i: i.get("releasedDate") or "", reverse=True)
    out = []
    for item in items[:cap]:
        pid = str(item.get("id") or "")
        url, description = known.get(pid), ""
        if not url and pid:
            detail = client.get(f"{API.format(slug=company.slug)}/{pid}")
            if detail.status_code != 200:
                continue
            d = detail.json()
            url = d.get("postingUrl")
            sections = (d.get("jobAd") or {}).get("sections") or {}
            description = "\n\n".join(html_to_text((s or {}).get("text") or "") for s in sections.values()
                                      if isinstance(s, dict))
        out.append(parse_item(item, company, url, description))
    return out


def parse_item(item: dict, company: Company, url: str | None, description: str = "") -> dict:
    loc = item.get("location") or {}
    place = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("region"),
                                                             (loc.get("country") or "").upper()) if x)
    place = place.replace(", ,", ",")
    mode = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else ""
    return {
        "external_id": str(item.get("id") or ""),
        "title": item.get("name"),
        "company": company.name or (item.get("company") or {}).get("name") or "",
        "location": place,
        "description": description,
        "apply_url": url,
        "posted_at": item.get("releasedDate"),
        "work_model": mode,
    }
