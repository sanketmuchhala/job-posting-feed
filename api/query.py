"""Build and run the /api/jobs query: filters, full-text search, sorting, pagination and facets.

All SQL is parameterized; user text only ever reaches the database as a bound parameter. Search text is
reduced to word tokens and each token is quoted, so FTS syntax in the input ("OR", "NEAR", "*", quotes,
column filters) has no effect.

Facets are disjunctive: each facet group is counted with every filter applied except its own, so selecting
"remote" still shows how many hybrid jobs match the other filters. One grouped query per group (bounded,
no N+1). Jobs have one row each, so COUNT(*) is exact; country counts COUNT(DISTINCT j.id) over
job_locations. Selected values are always returned, with count 0 if nothing matches.
Public rows: status = 'active' only, and every row's apply URL is re-checked against the URL gate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from api.params import Params
from db.store import DB
from ingest.public import canonical_id
from ingest.seo import job_path
from ingest.taxonomy import Taxonomy, load
from ingest.url_validator import is_direct, owner_slug

FACETS = ("category", "subcategory", "seniority", "work_mode", "country", "city", "company", "ats", "visa")
FACET_LIMIT = {"company": 100, "country": 60, "city": 100}
COLUMN = {
    "category": "j.category", "subcategory": "j.subcategory", "seniority": "j.seniority",
    "work_mode": "j.work_mode", "remote_scope": "j.remote_scope", "company": "j.company_slug", "ats": "j.ats",
    "visa": "j.visa_sponsorship",
}
# The employer's original posting time only; first_seen_at is our ingestion time and is never used as a
# posting date. Jobs without one never match posted_within and sort after dated jobs.
POSTED = "j.posted_at"
UNDATED_LAST = "CASE WHEN j.posted_at IS NULL THEN 1 ELSE 0 END"
SALARY_KEY = "COALESCE(j.salary_max, j.salary_min)"
SELECT = (
    "j.id, j.title, j.company, j.company_slug, j.location, j.city, j.region, j.country, j.remote_scope, "
    "j.work_mode, j.category, j.subcategory, j.seniority, j.salary_min, j.salary_max, j.salary_currency, "
    "j.salary_period, j.salary_source, j.visa_sponsorship, j.posted_at, j.first_seen_at, j.apply_url, "
    "j.apply_url_kind, j.ats, j.classification_status, j.classification_confidence, j.classification_source, "
    "j.repost_count_90d, j.external_id"
)
# When the role was first visible: the ATS publish date when it is earlier than our first sighting (as in
# ingest/lineage.py days_open). ISO-8601 UTC text compares correctly as strings on both dialects.
VISIBLE_SINCE = ("CASE WHEN j.posted_at IS NOT NULL AND j.posted_at < j.first_seen_at THEN j.posted_at "
                 "ELSE j.first_seen_at END")


def fts_tokens(q: str) -> list[str]:
    return re.findall(r"\w+", (q or "").lower(), re.UNICODE)[:12]


def fts5_match(tokens: list[str], column: str | None = None) -> str:
    body = " ".join(f'"{t}"' for t in tokens)
    return f"{column} : ({body})" if column else body


@dataclass
class Where:
    sql: list[str]
    args: list


def build_where(db: DB, p: Params, now: datetime, exclude: str | None = None) -> Where:
    w = Where(["j.status = 'active'"], [])
    if p.status != "all":
        w.sql.append("j.classification_status = ?")
        w.args.append(p.status)
    for group, values in p.filters.items():
        if group == exclude or not values:
            continue
        marks = ", ".join("?" * len(values))
        if group == "country":
            w.sql.append(f"EXISTS (SELECT 1 FROM job_locations l WHERE l.job_id = j.id AND l.country IN ({marks}))")
        elif group == "city":
            marks = ", ".join(["lower(?)"] * len(values))
            w.sql.append(f"EXISTS (SELECT 1 FROM job_locations l WHERE l.job_id = j.id AND lower(l.city) IN ({marks}))")
        else:
            w.sql.append(f"{COLUMN[group]} IN ({marks})")
        w.args += values
    if p.posted_within_hours:
        cutoff = (now - timedelta(hours=p.posted_within_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        w.sql.append(f"{POSTED} >= ?")
        w.args.append(cutoff)
    if p.salary_currency:
        w.sql.append("j.salary_currency = ?")
        w.args.append(p.salary_currency)
    if p.salary_period:
        w.sql.append("j.salary_period = ?")
        w.args.append(p.salary_period)
    if p.salary_min is not None:  # range overlap: the job's top of range reaches the requested minimum
        w.sql.append(f"{SALARY_KEY} >= ?")
        w.args.append(p.salary_min)
    if p.salary_max is not None:  # ... and its bottom of range is within the requested maximum
        w.sql.append("COALESCE(j.salary_min, j.salary_max) <= ?")
        w.args.append(p.salary_max)
    if p.has_salary is True:
        w.sql.append("(j.salary_min IS NOT NULL OR j.salary_max IS NOT NULL)")
    elif p.has_salary is False:
        w.sql.append("j.salary_min IS NULL AND j.salary_max IS NULL")
    if p.hide_stalled:  # staleness tier evergreen_or_stalled: > 60 days open or >= 3 reposts in 90 days
        w.sql.append(f"({VISIBLE_SINCE} >= ? AND j.repost_count_90d < 3)")
        w.args.append((now - timedelta(days=61)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    tokens = fts_tokens(p.q)
    if tokens:
        if db.dialect == "sqlite":
            w.sql.append("j.rowid IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?)")
            w.args.append(fts5_match(tokens))
        else:
            w.sql.append("j.search_tsv @@ plainto_tsquery('english', ?)")
            w.args.append(" ".join(tokens))
    return w


def _order(db: DB, p: Params) -> tuple[str, list]:
    tokens = fts_tokens(p.q)
    if p.sort == "relevance" and tokens:
        if db.dialect == "sqlite":
            # title hits first, then bm25 (title 10x, company 3x, description 1x), then newest, then id
            return (
                "CASE WHEN j.rowid IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?) THEN 0 ELSE 1 END, "
                "(SELECT bm25(jobs_fts, 10.0, 3.0, 1.0) FROM jobs_fts WHERE jobs_fts MATCH ? AND rowid = j.rowid), "
                f"{UNDATED_LAST}, {POSTED} DESC, j.id",
                [fts5_match(tokens, "title"), fts5_match(tokens)],
            )
        q = " ".join(tokens)
        return (
            "CASE WHEN to_tsvector('english', j.title) @@ plainto_tsquery('english', ?) THEN 0 ELSE 1 END, "
            f"ts_rank(j.search_tsv, plainto_tsquery('english', ?)) DESC, {UNDATED_LAST}, {POSTED} DESC, j.id",
            [q, q],
        )
    return {
        "newest": (f"{UNDATED_LAST}, {POSTED} DESC, j.id", []),
        "oldest": (f"{UNDATED_LAST}, {POSTED} ASC, j.id", []),
        "company": ("j.company, j.title, j.id", []),
        "salary_desc": (f"CASE WHEN {SALARY_KEY} IS NULL THEN 1 ELSE 0 END, {SALARY_KEY} DESC, j.id", []),
        "salary_asc": (f"CASE WHEN {SALARY_KEY} IS NULL THEN 1 ELSE 0 END, "
                       f"COALESCE(j.salary_min, j.salary_max) ASC, j.id", []),
    }.get(p.sort, (f"{UNDATED_LAST}, {POSTED} DESC, j.id", []))


def _row(r: tuple, tax: Taxonomy) -> dict:
    (jid, title, company, slug, location, city, region, country, scope, mode, cat, sub, level, smin, smax, cur,
     period, ssrc, visa, posted, first_seen, url, kind, ats, cstatus, conf, csrc, reposts, ext) = r
    # The role's own page on the site, which ingest.seo writes for every active classified role. Same function,
    # so the path always matches the file name.
    page = (job_path({"canonical_id": canonical_id(ats, slug, ext), "company_slug": slug, "title": title})
            if cstatus == "classified" and ext else "")
    return {
        "id": jid, "title": title, "company": company, "company_slug": slug, "location": location,
        "city": city, "region": region, "country": country, "remote_scope": scope, "work_mode": mode,
        "category": cat, "category_label": tax.categories[cat].label if cat in tax.categories else None,
        "subcategory": sub, "subcategory_label": tax.subcategories[sub].label if sub in tax.subcategories else None,
        "seniority": level,
        "salary": ({"min": smin, "max": smax, "currency": cur, "period": period, "source": ssrc}
                   if (smin is not None or smax is not None) else None),
        "visa_sponsorship": visa, "posted_at": posted, "first_seen_at": first_seen, "apply_url": url,
        "apply_url_kind": kind, "ats": ats,
        "classification": {"status": cstatus, "confidence": conf, "source": csrc},
        "repost_count_90d": reposts or 0,
        "page": page,
    }


def facets(db: DB, p: Params, now: datetime, tax: Taxonomy) -> dict:
    out = {}
    for group in FACETS:
        w = build_where(db, p, now, exclude=group)
        where = " AND ".join(w.sql)
        limit = FACET_LIMIT.get(group, 500)
        if group == "country":
            sql = (f"SELECT l.country, COUNT(DISTINCT j.id) FROM jobs j JOIN job_locations l ON l.job_id = j.id "
                   f"WHERE {where} AND l.country IS NOT NULL GROUP BY l.country ORDER BY 2 DESC, 1 LIMIT {limit}")
        elif group == "city":
            sql = (f"SELECT MIN(l.city), COUNT(DISTINCT j.id) FROM jobs j JOIN job_locations l ON l.job_id = j.id "
                   f"WHERE {where} AND l.city IS NOT NULL GROUP BY lower(l.city) ORDER BY 2 DESC, 1 LIMIT {limit}")
        elif group == "company":
            sql = (f"SELECT j.company_slug, COUNT(*) FROM jobs j WHERE {where} "
                   f"GROUP BY j.company_slug ORDER BY 2 DESC, 1 LIMIT {limit}")
        else:
            col = COLUMN[group]
            sql = (f"SELECT {col}, COUNT(*) FROM jobs j WHERE {where} AND {col} IS NOT NULL "
                   f"GROUP BY {col} ORDER BY 2 DESC, 1 LIMIT {limit}")
        rows = db.query(sql, w.args)
        if group == "company":  # display names in one extra query (keeps the count on the covering index)
            names = dict(db.query(
                f"SELECT company_slug, MAX(company) FROM jobs WHERE company_slug IN ({', '.join('?' * len(rows))}) "
                "GROUP BY company_slug", [r[0] for r in rows])) if rows else {}
            rows = [(r[0], r[1], names.get(r[0], r[0])) for r in rows]
        items = []
        for r in rows:
            value, count = r[0], r[1]
            item = {"value": value, "count": count}
            if group == "company":
                item["label"] = r[2]
            elif group == "category" and value in tax.categories:
                item["label"] = tax.categories[value].label
            elif group == "subcategory" and value in tax.subcategories:
                item["label"] = tax.subcategories[value].label
                item["category"] = tax.subcategories[value].category
            items.append(item)
        fold = (lambda v: str(v).lower()) if group == "city" else (lambda v: v)
        chosen = {fold(v) for v in p.filters.get(group, [])}
        have = {fold(i["value"]) for i in items}
        for v in p.filters.get(group, []):
            if fold(v) not in have:
                items.append({"value": v, "count": 0, "selected": True})
                have.add(fold(v))
        for i in items:
            if fold(i["value"]) in chosen:
                i["selected"] = True
        out[group] = items
    return out


def search(db: DB, p: Params, now: datetime | None = None, tax: Taxonomy | None = None,
           with_facets: bool = True) -> dict:
    tax = tax or load()
    now = now or datetime.now(UTC)
    w = build_where(db, p, now)
    where = " AND ".join(w.sql)
    ((total,),) = db.query(f"SELECT COUNT(*) FROM jobs j WHERE {where}", w.args)
    order, order_args = _order(db, p)
    offset = (p.page - 1) * p.page_size
    rows = db.query(f"SELECT {SELECT} FROM jobs j WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                    [*w.args, *order_args, p.page_size, offset])
    results, withheld = [], 0
    for r in rows:
        if not is_direct(r[21], owner_slug(r[23], r[3])):  # defence in depth: never serve a link that fails the gate
            withheld += 1
            continue
        results.append(_row(r, tax))
    ((data_revision,),) = db.query("SELECT revision FROM collection_state WHERE id = 1")
    body = {
        "results": results,
        "meta": {
            "total": total, "page": p.page, "page_size": p.page_size,
            "pages": (total + p.page_size - 1) // p.page_size, "sort": p.sort,
            "taxonomy_version": tax.version, "withheld": withheld, "data_revision": data_revision,
            "generated_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        },
    }
    if with_facets:
        body["facets"] = facets(db, p, now, tax)
    return body
