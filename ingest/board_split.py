"""The homepage's data, split and packed: data/board/cs.json and data/board/other.json.

data/jobs.json (every open job, one array per row) stays as the public, documented export. The board no
longer downloads it: by default it shows CS roles only (status "classified"), so it loads cs.json, and
fetches other.json (non-CS, uncategorized and pending roles) only when someone picks another "Show" option.

Both files decode (web/assets/js/board-data.js, decode() here) to exactly the data/jobs.json shape for their
rows. Packing, all lossless:
  companies   [[name, company_slug, url_prefix], ...]; each row stores its company's index
  dict        per low-cardinality column (ats, category, subcategory, seniority, work_mode, remote_scope, visa,
              salary_currency, salary_period, classification, work_model): values in frequency order;
              rows store indexes (null stays null)
  url         the row's apply URL minus its company's longest common URL prefix
  page        "#" + the 8-hex hash when the role page path is the one seo.job_path() derives from an ASCII
              title and the company slug; else the path as is ("" when the role has no page)
"""

from __future__ import annotations

import os
import re
from collections import Counter

FORMAT = "board-1"
DICT_COLUMNS = ("ats", "category", "subcategory", "seniority", "work_mode", "remote_scope", "visa",
                "salary_currency", "salary_period", "classification", "work_model")
_PAGE = re.compile(r"^/jobs/([a-z0-9-]+)/([a-z0-9-]+)-([0-9a-f]{8})/$")


def _slugify(text: str, limit: int) -> str:  # ingest.seo.slugify, restated so the JS port has one reference
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:limit].rstrip("-") or "role"


def _page_hash(page: str, slug: str, title: str) -> str | None:
    """The 8-hex hash when page is exactly the derivable path (ASCII titles only, so JS and Python agree)."""
    m = _PAGE.match(page or "")
    if not m or not (title or "").isascii() or not (slug or "").isascii():
        return None
    if m.group(1) != _slugify(slug, 80) or m.group(2) != _slugify(title, 60):
        return None
    return m.group(3)


def encode(data: dict, rows: list[list]) -> dict:
    cols = data["columns"]
    at = {c: i for i, c in enumerate(cols)}
    by_company: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        by_company.setdefault((r[at["company"]], r[at["company_slug"]]), []).append(r[at["url"]] or "")
    companies = sorted(by_company, key=lambda k: -len(by_company[k]))
    cindex = {k: i for i, k in enumerate(companies)}
    prefix = {k: os.path.commonprefix(by_company[k]) for k in companies}
    dicts = {c: [v for v, _ in Counter(r[at[c]] for r in rows if r[at[c]] is not None).most_common()]
             for c in DICT_COLUMNS if c in at}
    dindex = {c: {v: i for i, v in enumerate(vals)} for c, vals in dicts.items()}
    packed_cols = [c for c in cols if c not in ("company", "company_slug")]
    out_rows = []
    for r in rows:
        key = (r[at["company"]], r[at["company_slug"]])
        packed = [cindex[key]]
        for c in packed_cols:
            v = r[at[c]]
            if c in dindex:
                v = None if v is None else dindex[c][v]
            elif c == "url":
                v = (v or "")[len(prefix[key]):]
            elif c == "page":
                h = _page_hash(v, key[1], r[at["title"]])
                v = "#" + h if h else (v or "")
            packed.append(v)
        out_rows.append(packed)
    meta = {k: v for k, v in data.items() if k not in ("jobs", "columns")}
    return {"format": FORMAT, **meta, "columns": cols, "packed": packed_cols,
            "companies": [[name, slug, prefix[(name, slug)]] for name, slug in companies],
            "dict": dicts, "rows": out_rows}


def decode(doc: dict) -> dict:
    """The data/jobs.json-shaped dict for doc's rows (the reference for web/assets/js/board-data.js)."""
    if doc.get("format") != FORMAT:
        raise ValueError(f"unknown board data format {doc.get('format')!r}")
    cols, packed = doc["columns"], doc["packed"]
    jobs = []
    for r in doc["rows"]:
        name, slug, prefix = doc["companies"][r[0]]
        vals = {"company": name, "company_slug": slug}
        for c, v in zip(packed, r[1:], strict=True):
            if c in doc["dict"]:
                v = None if v is None else doc["dict"][c][v]
            elif c == "url":
                v = prefix + v if (prefix or v) else v
            elif c == "page" and isinstance(v, str) and v.startswith("#"):
                v = f"/jobs/{_slugify(slug, 80)}/{_slugify(vals['title'], 60)}-{v[1:]}/"
            vals[c] = v
        jobs.append([vals[c] for c in cols])
    meta = {k: v for k, v in doc.items() if k not in ("format", "columns", "packed", "companies", "dict", "rows")}
    return {**meta, "columns": cols, "jobs": jobs}


def split(data: dict) -> dict[str, dict]:
    """{"cs": ..., "other": ...}: CS roles (classification "classified") and everything else."""
    at = data["columns"].index("classification")
    cs = [r for r in data["jobs"] if r[at] == "classified"]
    other = [r for r in data["jobs"] if r[at] != "classified"]
    return {"cs": encode(data, cs), "other": encode(data, other)}
