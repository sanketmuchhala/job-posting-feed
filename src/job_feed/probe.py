"""`inspect-url`: what a single jobright.ai job page actually serves to a plain HTTP client.

One GET, no login, no JavaScript, no crawling. The result tells Customize-Resume whether a job
description can be read from the page or must be pasted by hand.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from job_feed.normalize import canonical_url, jobright_id

UA = "Mozilla/5.0 (compatible; job-feed-probe/0.1)"


def _jsonld_types(html: str) -> list[str]:
    types: list[str] = []
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type"):
                t = item["@type"]
                types.extend(t if isinstance(t, list) else [t])
    return types


def probe_url(url: str, *, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    with httpx.Client(follow_redirects=True, timeout=20, transport=transport,
                      headers={"User-Agent": UA, "Accept": "text/html"}) as http:
        r = http.get(url)
    html = r.text if "html" in r.headers.get("content-type", "") else ""
    next_data = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    nd_keys: list[str] = []
    has_jd_text = False
    if next_data:
        try:
            nd = json.loads(next_data[1])
            props = (nd.get("props") or {}).get("pageProps") or {}
            nd_keys = sorted(props)[:15]
            blob = json.dumps(props)
            has_jd_text = bool(re.search(r'"(jobDescription|description|responsibilities|jdCoreSkills|'
                                         r'jobSummary|qualifications)"', blob))
        except ValueError:
            pass
    text = re.sub(r"<[^>]+>", " ", html)
    return {
        "url": canonical_url(url),
        "jobright_id": jobright_id(url),
        "probed_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "status": r.status_code,
        "redirects": [f"{h.status_code} -> {h.headers.get('location', '')[:120]}" for h in r.history],
        "final_url": canonical_url(str(r.url)),
        "content_type": r.headers.get("content-type", ""),
        "html_bytes": len(html),
        "jsonld_types": _jsonld_types(html),
        "has_next_data": bool(next_data),
        "next_data_page_props": nd_keys,
        "next_data_has_description_fields": has_jd_text,
        "has_apply_or_employer_link": bool(re.search(r'(originalUrl|applyLink|applyUrl|"url"\s*:\s*"https?://'
                                                     r'(?!jobright))', html)),
        "login_wall_markers": bool(re.search(r"\b(sign in|log in|sign up to (see|view))\b", text, re.I)),
        "needs_javascript_markers": bool(re.search(r"enable javascript|<noscript", html, re.I)),
        "visible_text_chars": len(" ".join(text.split())),
    }


def write_probe_doc(result: dict[str, Any], path: Path) -> None:
    jd = result["jsonld_types"]
    readable = "JobPosting" in jd or result["next_data_has_description_fields"]
    verdict = ("The page serves the job description to a plain HTTP client (JSON-LD JobPosting or "
               "__NEXT_DATA__ description fields), so Customize-Resume can read it without a browser."
               if readable else
               "No machine-readable job description was found without JavaScript or login, so "
               "Customize-Resume should open the employer link or ask for the description to be pasted.")
    if result["status"] >= 400:
        verdict = f"The page answered HTTP {result['status']}; treat jobright URLs as unreadable and fall back."
    lines = [
        "# jobright.ai job URL probe", "",
        "Written by `job-feed inspect-url`. One plain GET with no login and no JavaScript, to decide how "
        "Customize-Resume fetches job descriptions (Milestone 3).", "",
        "| Field | Value |", "| --- | --- |",
        *[f"| {k} | `{json.dumps(v, ensure_ascii=False)}` |" for k, v in result.items()],
        "", "## What this means", "", verdict, "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
