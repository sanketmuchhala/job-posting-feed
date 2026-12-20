"""Hacker News "Ask HN: Who is hiring?" (monthly thread by the whoishiring account).

Documented public APIs, read-only, no auth:
  thread  https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring  (newest first)
  posts   https://hn.algolia.com/api/v1/items/{id}  (the whole thread in one request)
          (official API docs: https://github.com/HackerNews/API and https://hn.algolia.com/api)

One record per top-level comment that follows the thread's convention, first line
"Company | Role | Location | REMOTE | ...". A comment is used only when its first line names a role
(a field with an engineering/technical job word) and it links to an https page the URL gate accepts
(the employer's own site or ATS page; never news.ycombinator.com, aggregators or shorteners). Nothing is
guessed: a comment without a role field or a usable link is skipped (counted, never stored).

These links are outside the ATS feeds, so their liveness is checked separately (check_liveness): each
URL is in one of 24 hourly buckets (sha256(url) % 24) and is checked once a day, at most 1 request per
second per host, HEAD first, falling back to a GET of the first 4 KB when HEAD is not allowed (405).
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from ingest.base import BoardNotFound, Company, UpstreamGlitch
from ingest.http import PoliteClient, RobotsDisallowed
from ingest.url_validator import is_direct

ATS = "hn_whoishiring"
SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
ITEM = "https://hn.algolia.com/api/v1/items/{id}"
THREAD_TITLE = re.compile(r"^Ask HN: Who is hiring\? \(", re.I)
BUCKETS = 24
ROLE_WORDS = re.compile(
    r"\b(engineer\w*|developer|scientist|designer|architect|sre|devops|programmer|researcher|analyst|"
    r"founding|cto|tech lead|swe|ml|machine learning|data|security|infrastructure|platform|backend|frontend|"
    r"full[- ]?stack|mobile|ios|android|qa|product manager)\b", re.I)
MODE = {"remote": "remote", "onsite": "onsite", "on-site": "onsite", "on site": "onsite", "hybrid": "hybrid"}
_HREF = re.compile(r'<a\s+[^>]*href="([^"]+)"', re.I)
_TAG = re.compile(r"<[^>]+>")
CLOSED_PHRASES = re.compile(r"no longer accepting applications|position has been filled|job is no longer available|"
                            r"this job has expired|posting has closed", re.I)


def latest_thread(client: PoliteClient) -> dict:
    resp = client.get(SEARCH, params={"tags": "story,author_whoishiring", "hitsPerPage": "10"})
    resp.raise_for_status()
    for hit in resp.json().get("hits") or []:
        if THREAD_TITLE.match(str(hit.get("title") or "")):
            return hit
    raise BoardNotFound("no 'Who is hiring?' thread among the whoishiring account's recent stories")


def fetch(client: PoliteClient, company: Company, known: dict[str, str] | None = None) -> list[dict]:
    thread = latest_thread(client)
    resp = client.get(ITEM.format(id=thread["objectID"]))
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("children"), list):
        raise UpstreamGlitch("HN item API: unexpected JSON shape")
    return parse(data, company)


@dataclass
class Post:
    company: str
    title: str
    location: str
    work_model: str
    url: str


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment)).split())


def parse_post(text: str) -> Post | None:
    """The first-line convention, or None when the comment does not follow it."""
    if not text:
        return None
    first = re.split(r"<p>", text, maxsplit=1, flags=re.I)[0]
    fields = [f.strip() for f in _plain(first).split("|")]
    fields = [f for f in fields if f]
    if len(fields) < 3:
        return None
    company = re.sub(r"\s*\([^)]*\)\s*$", "", fields[0]).strip()
    role = next((f for f in fields[1:] if ROLE_WORDS.search(f) and len(f) <= 120), "")
    if not company or not role:
        return None
    rest = [f for f in fields[1:] if f != role]
    mode = ""
    for f in rest:
        m = re.search(r"\b(remote|on-?site|on site|hybrid)\b", f, re.I)
        if m:
            mode = MODE.get(m.group(1).lower(), "onsite")
            break
    location = " | ".join(f for f in rest if not re.search(r"\$|\bfull[- ]?time\b|\bpart[- ]?time\b|\bcontract\b|"
                                                         r"\bequity\b|\bvisa\b|\bintern", f, re.I))[:200]
    links = [html.unescape(h) for h in _HREF.findall(text)]
    url = next((u for u in links if u.startswith("https://") and "ycombinator.com" not in urlsplit(u).netloc
                and is_direct(u)), "")
    if not url:
        return None
    return Post(company=company[:120], title=role, location=location, work_model=mode, url=url)


def parse(item: dict, company: Company) -> list[dict]:
    out = []
    for c in item.get("children") or []:
        if not isinstance(c, dict) or c.get("type") not in (None, "comment") or not c.get("text"):
            continue
        post = parse_post(str(c["text"]))
        if not post:
            continue
        description = _plain(re.sub(r"<p>", "\n", str(c["text"]), flags=re.I))
        out.append({
            "external_id": str(c.get("id") or ""),
            "title": post.title,
            "company": post.company,
            "location": post.location,
            "description": description,
            "apply_url": post.url,
            "posted_at": c.get("created_at"),
            "work_model": post.work_model,
            "structured": {"workplaceType": post.work_model or None, "hn_item": c.get("id")},
        })
    return out


# ----- liveness of external links -----

def bucket(url: str) -> int:
    return int(hashlib.sha256(url.encode()).hexdigest(), 16) % BUCKETS


def check_liveness(client: PoliteClient, url: str) -> str:
    """'expired' | 'alive' | 'unknown'. Only a clear signal expires a link: 404/410, a redirect to the
    site's root, or a closed-posting phrase in the first 4 KB. Errors and blocks are 'unknown'."""
    try:
        resp = client.head(url)
        if resp.status_code == 405:
            resp = client.get(url, accept="text/html", extra_headers={"Range": "bytes=0-4095"})
    except (httpx.HTTPError, RobotsDisallowed):
        return "unknown"
    if resp.status_code in (404, 410):
        return "expired"
    if not 200 <= resp.status_code < 300:
        return "unknown"
    final = urlsplit(str(resp.url))
    if urlsplit(url).path.strip("/") and not final.path.strip("/") and not final.query:
        return "expired"  # the posting now redirects to the home page
    if resp.request.method == "GET" and CLOSED_PHRASES.search(resp.text[:4096]):
        return "expired"
    return "alive"


def check_due(db, client: PoliteClient, hour: int, now: str, limit: int = 300) -> dict[str, int]:
    """Check the active HN jobs whose URL falls in this hour's bucket; expire only clear 'gone' links."""
    counts = {"checked": 0, "expired": 0, "alive": 0, "unknown": 0}
    rows = db.query("SELECT id, apply_url FROM jobs WHERE status = 'active' AND ats = ? ORDER BY id", (ATS,))
    for jid, url in rows:
        if bucket(url) != hour % BUCKETS:
            continue
        if counts["checked"] >= limit:
            break
        verdict = check_liveness(client, url)
        counts["checked"] += 1
        counts[verdict] += 1
        if verdict == "expired":
            db.execute("UPDATE jobs SET status = 'expired', status_changed_at = ?, last_checked_at = ? WHERE id = ?",
                       (now, now, jid))
        else:
            db.execute("UPDATE jobs SET last_checked_at = ? WHERE id = ?", (now, jid))
    db.commit()
    return counts
