"""Workday career sites ({tenant}.{wdN}.myworkdayjobs.com/{site}).

Workday publishes no documented public job API. Its public career sites load jobs from a JSON endpoint,
which this worker reads the same way the site does. The owner approved this source on 2026-12-20, knowing
it is not a documented API (see ATTRIBUTION.md). robots.txt is honoured for every URL, so a tenant whose
robots.txt disallows the endpoint is skipped, never worked around. No login, cookies or browser are used.

POST https://{host}/wday/cxs/{tenant}/{site}/jobs  {"limit": 20, "offset": N, "appliedFacets": {}, "searchText": ""}
    -> {"total", "jobPostings": [{"title", "externalPath", "locationsText", "postedOn", "bulletFields"}]}
GET  https://{host}/wday/cxs/{tenant}/{site}{externalPath}
    -> {"jobPostingInfo": {"jobDescription" (HTML), "startDate", "location", "remoteType", "externalUrl"}}

The list has no description or exact date, so each job without a stored description gets one detail
call, at most DETAIL_CAP (30) per company per run, in list order; the rest are fetched on later runs. Until
then a job keeps the list's relative date ("Posted 3 Days Ago"), counted back from the fetch time.
The apply URL is the job's page on the company's own career site: https://{host}/{site}{externalPath}.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta

from ingest.base import BoardNotFound, Company
from ingest.http import PoliteClient
from ingest.normalize import html_to_text

log = logging.getLogger(__name__)

ATS = "workday"
PAGE = 20  # Workday's maximum page size
DEFAULT_MAX = 600
DETAIL_CAP = 30
POSTED = re.compile(r"posted\s+(today|yesterday|(\d+)\+?\s+days?\s+ago)", re.I)


def board(company: Company) -> tuple[str, str]:
    """(host, site) from the slug (tenant) and board ("wd5/SiteName")."""
    wd, _, site = company.board.partition("/")
    if not re.fullmatch(r"wd\d{1,3}", wd or "") or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", site or ""):
        raise BoardNotFound(f"workday board for {company.slug!r} must look like 'wd5/SiteName', got {company.board!r}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", company.slug):
        raise BoardNotFound(f"workday tenant {company.slug!r} is not valid")
    return f"{company.slug}.{wd}.myworkdayjobs.com", site


def relative_posted(text: str, fetched: datetime) -> str | None:
    m = POSTED.search(text or "")
    if not m or "+" in m.group(0):  # "30+ Days Ago": the real date is unknown
        return None
    word = m.group(1).lower()
    days = 0 if word == "today" else 1 if word == "yesterday" else int(m.group(2))
    return (fetched - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None,
          now: datetime | None = None, detail_cap: int | None = None) -> list[dict]:
    known = known or {}
    detail_cap = DETAIL_CAP if detail_cap is None else detail_cap
    host, site = board(company)
    api = f"https://{host}/wday/cxs/{company.slug}/{site}"
    cap = company.max_jobs or DEFAULT_MAX
    items: list[dict] = []
    total = None
    while len(items) < cap:
        resp = client.post(f"{api}/jobs", json={"appliedFacets": {}, "limit": PAGE, "offset": len(items),
                                                "searchText": ""})
        if resp.status_code in (404, 422) and not items:
            raise BoardNotFound(f"workday site {company.slug}/{site} not found")
        resp.raise_for_status()
        data = resp.json()
        if total is None:
            total = int(data.get("total") or 0)  # later pages may report 0
        batch = [j for j in data.get("jobPostings") or [] if j.get("externalPath")]
        items.extend(batch)
        if not batch or len(items) >= total:
            break
    fetched = now or datetime.now(UTC)
    out, details = [], 0
    for item in items[:cap]:
        path = item["externalPath"]
        url = f"https://{host}/{site}{path}"
        info: dict = {}
        if path not in known and details < detail_cap:
            details += 1
            d = client.get(f"{api}{path}")
            if d.status_code == 200:
                info = (d.json() or {}).get("jobPostingInfo") or {}
            elif d.status_code == 429:  # still refused after the client's backoff: no more detail calls this run
                log.warning("workday/%s: detail requests rate-limited; the rest wait for the next run", company.slug)
                details = detail_cap
        out.append(parse_item(item, company, url, info, fetched))
    return out


def parse_item(item: dict, company: Company, url: str, info: dict, fetched: datetime) -> dict:
    remote = str(info.get("remoteType") or "").lower()
    mode = "remote" if "remote" in remote else "hybrid" if "hybrid" in remote else (
        "on site" if any(w in remote for w in ("on-site", "onsite", "on site", "office")) else "")
    workplace = {"remote": "remote", "hybrid": "hybrid", "on site": "onsite"}.get(mode)
    posted = info.get("startDate") or relative_posted(item.get("postedOn") or "", fetched)
    return {
        "external_id": item["externalPath"],
        "title": item.get("title"),
        "company": company.name,
        "location": info.get("location") or item.get("locationsText") or "",
        "description": html_to_text(info.get("jobDescription") or ""),
        "apply_url": url,
        "posted_at": posted,
        "work_model": mode,
        "structured": {"workplaceType": workplace} if workplace else {},
    }
