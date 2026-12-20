"""Static open-data artifacts for jobsboard.dev, written next to the site by `python -m ingest.export`.

Every file is static (GitHub Pages behind Cloudflare's CDN): no Worker invocation serves any of them.
Scope: active jobs the classifier labels CS/technology (classification_status = 'classified').

  v1/jobs.json             envelope {meta, jobs} of full records (no descriptions)
  v1/jobs.jsonl            one record per line
  v1/index-compact.json    minimal columns for the Worker and the browser; gzip < COMPACT_BUDGET bytes
                           (freshest, non-stalled roles first; meta says how many were left out)
  v1/fresh-24h.json        first seen in the last 24 h with no reposts
  v1/jobs/{bb}/{hash}.json one file per job: Markdown description (<= 4,000 chars) + lineage history
  v1/companies.json        per-company observational statistics
  v1/stats.json, v1/meta.json, v1/schema.json (JSON Schema 2020-12 of a job record)
  v1/{ai,fresh-24h,remote,h1b}.md   Markdown tables with YAML front matter
  v1/cli/{ai,h1b,fresh}.txt         pre-rendered 92-column terminal tables (ANSI colours)
  feeds/*.xml, feeds/company/{slug}.xml   Atom 1.0
  badges/*.svg, badges/company/{slug}.svg  flat badges, < 2 KB each
"""

from __future__ import annotations

import gzip
import hashlib
import json
import statistics
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from ingest import lineage
from ingest.lineage import OBSERVATIONAL_NOTE, parse_ts, stamp
from ingest.public import CATEGORIES, SENIORITIES, canonical_id, jd_markdown, record, shard_path

SITE = "https://jobsboard.dev"
MCP_URL = f"{SITE}/mcp"
COMPACT_BUDGET = 350_000
COMPACT_TARGET = 340_000  # leave headroom under the hard budget
MD_ROWS = 100
FEED_ENTRIES = 100
TOP_COMPANIES = 100
CLI_ROWS = 40
COMPACT_FIELDS = ["id", "c", "t", "cat", "wm", "sen", "visa", "min_usd", "max_usd", "d", "r", "tier", "tags",
                  "ai", "loc", "fs", "h", "url"]  # h: whole hours since first seen, at generated_at
TIER_CODE = {t: i for i, t in enumerate(lineage.TIERS)}


def _dump(path: Path, obj, pretty: bool = False) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"))
    path.write_text(text + "\n")
    return len(text) + 1


def load_rows(db) -> tuple[list[dict], list[dict]]:
    """(active CS jobs, recently closed CS jobs) as dicts of jobs columns."""
    cols = [c[1] for c in db.query("PRAGMA table_info(jobs)")] if db.dialect == "sqlite" else [
        c[0] for c in db.query("SELECT column_name FROM information_schema.columns WHERE table_name = 'jobs' "
                               "ORDER BY ordinal_position")]
    rows = db.query("SELECT * FROM jobs WHERE classification_status = 'classified' ORDER BY id")
    jobs = [dict(zip(cols, r, strict=True)) for r in rows]
    return [j for j in jobs if j["status"] == "active"], [j for j in jobs if j["status"] != "active"]


def sectors() -> dict[str, str]:
    from ingest.config import load_companies
    try:
        return {c.slug.lower(): c.sector for c in load_companies()}
    except (OSError, ValueError):
        return {}


def compact_row(r: dict, companies: dict[str, int], now: datetime | None = None) -> list:
    comp = r["compensation"] or {}
    live = r["liveness"]
    seen = parse_ts(live["first_seen_at"])
    hours = max(0, int((now - seen).total_seconds() // 3600)) if now and seen else None
    return [r["canonical_id"], companies[r["company_slug"]], r["title"][:120], r["category"], r["work_model"],
            r["seniority"], {True: 1, False: 0}.get(r["visa_sponsorship"]), comp.get("min_usd"), comp.get("max_usd"),
            live["days_open"], live["repost_count_90d"], TIER_CODE[live["staleness_tier"]], r["stack_tags"][:6],
            r["ai_coding_tools"], (r["location"] or "")[:60], (live["first_seen_at"] or "")[:10], hours, r["apply_url"]]


def build_compact(recs: list[dict], snapshot: str) -> tuple[dict, int]:
    """Largest freshest-first prefix of the jobs whose gzip size fits COMPACT_TARGET."""
    order = sorted(recs, key=lambda r: (r["liveness"]["staleness_tier"] == "evergreen_or_stalled",
                                        r["liveness"]["days_open"], r["canonical_id"]))

    def doc(n: int) -> dict:
        chosen = order[:n]
        names: dict[str, int] = {}
        companies = []
        for r in chosen:
            if r["company_slug"] not in names:
                names[r["company_slug"]] = len(companies)
                companies.append([r["company_slug"], r["company"]])
        return {"v": 1, "generated_at": snapshot, "fields": COMPACT_FIELDS,
                "tiers": list(lineage.TIERS), "companies": companies,
                "jobs": [compact_row(r, names, parse_ts(snapshot)) for r in chosen],
                "meta": {"total_active": len(recs), "included": len(chosen), "trimmed": len(recs) - len(chosen),
                         "order": "non-stalled first, then fewest days open",
                         "observational_note": OBSERVATIONAL_NOTE}}

    def size(n: int) -> int:
        return len(gzip.compress(json.dumps(doc(n), separators=(",", ":")).encode(), 9))

    lo, hi = 0, len(order)
    if size(hi) <= COMPACT_TARGET:
        lo = hi
    else:
        while lo < hi:  # largest n with size(n) <= target
            mid = (lo + hi + 1) // 2
            if size(mid) <= COMPACT_TARGET:
                lo = mid
            else:
                hi = mid - 1
    final = doc(lo)
    return final, size(lo)


def company_stats(active: list[dict], closed: list[dict], recs: list[dict], now: datetime, start: str,
                  sector_of: dict[str, str]) -> list[dict]:
    burn_in = (parse_ts(start) or now) + timedelta(days=7)
    by_co: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_co[r["company_slug"]].append(r)
    closed_by: dict[str, list[dict]] = defaultdict(list)
    for j in closed:
        closed_by[j["company_slug"]].append(j)
    first_seen = {j["company_slug"]: j for j in active}
    out = []
    for slug, items in by_co.items():
        days = [r["liveness"]["days_open"] for r in items]
        lifespans = []
        for j in closed_by[slug]:
            end, seen, posted = parse_ts(j.get("status_changed_at")), parse_ts(j["first_seen_at"]), parse_ts(
                j.get("posted_at"))
            begin = min(t for t in (seen, posted) if t) if (seen or posted) else None
            if not end or not begin:
                continue
            if posted is None and seen < burn_in:  # left-truncated: seen at launch, true start unknown
                continue
            lifespans.append((end - begin).total_seconds() / 3600)

        def window(d: int, items=items, gone_jobs=closed_by[slug]) -> int:
            cut = now - timedelta(days=d)
            new = sum(1 for r in items if (parse_ts(r["liveness"]["first_seen_at"]) or now) >= cut)
            gone = sum(1 for j in gone_jobs if (parse_ts(j.get("status_changed_at")) or cut - timedelta(1)) >= cut)
            return new - gone
        out.append({
            "company_slug": slug,
            "company": items[0]["company"],
            "sector": sector_of.get(slug, "other"),
            "ats_provider": items[0]["ats_provider"],
            "open_count": len(items),
            "velocity_7d": window(7),
            "velocity_30d": window(30),
            "median_days_open": statistics.median(days) if days else None,
            "median_time_to_close_hours": round(statistics.median(lifespans), 1) if lifespans else None,
            "closed_sample_n": len(lifespans),
            "share_open_60d_plus": round(sum(1 for d in days if d > 60) / len(days), 3) if days else 0,
            "repost_count_90d": sum(1 for r in items if r["liveness"]["repost_count_90d"] > 0),
            "direct_ats_ratio": 1.0,
            "feed": f"{SITE}/feeds/company/{slug}.xml" if slug in first_seen else None,
        })
    return sorted(out, key=lambda c: (-c["open_count"], c["company_slug"]))


def schema() -> dict:
    s = {"type": ["string", "null"]}
    i = {"type": ["integer", "null"]}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{SITE}/v1/schema.json",
        "title": "jobsboard.dev job record",
        "description": "One active technology job from an employer's public ATS board. " + OBSERVATIONAL_NOTE,
        "type": "object",
        "required": ["canonical_id", "company", "company_slug", "title", "ats_provider", "apply_url", "liveness"],
        "properties": {
            "canonical_id": {"type": "string", "description": "{ats_provider}:{company_slug}:{ats_job_id}"},
            "lineage_id": s, "company": {"type": "string"}, "company_slug": {"type": "string"},
            "title": {"type": "string"}, "ats_provider": {"type": "string"},
            "apply_url": {"type": "string", "format": "uri", "pattern": "^https://"},
            "direct_ats_verified": {"type": "boolean"}, "location": {"type": "string"}, "country": s,
            "work_model": {"enum": ["remote", "hybrid", "onsite", None]},
            "seniority": {"enum": [*SENIORITIES, None]}, "category": {"enum": list(CATEGORIES)},
            "sector": {"type": "string"},
            "compensation": {"type": ["object", "null"], "properties": {
                "min": {"type": ["number", "null"]}, "max": {"type": ["number", "null"]}, "currency": s,
                "period": s, "min_usd": i, "max_usd": i, "source": {"enum": ["ats", "description"]}}},
            "visa_sponsorship": {"type": ["boolean", "null"]},
            "stack_tags": {"type": "array", "items": {"type": "string"}},
            "ai_coding_tools": {"type": "array", "items": {"type": "string"}},
            "liveness": {"type": "object", "required": ["status", "days_open", "repost_count_90d", "staleness_tier"],
                         "properties": {"status": {"enum": ["open", "closed"]}, "first_seen_at": s,
                                        "last_verified_at": s, "days_open": {"type": "integer", "minimum": 0},
                                        "repost_count_90d": {"type": "integer", "minimum": 0},
                                        "staleness_tier": {"enum": list(lineage.TIERS)}}},
        },
    }


def _money(c: dict | None) -> str:
    if not c or c.get("min_usd") is None:
        return ""
    lo, hi = c["min_usd"], c.get("max_usd")
    k = lambda v: f"${round(v / 1000)}k"  # noqa: E731
    return f"{k(lo)}-{k(hi)} ({c['source']})" if hi and hi != lo else f"{k(lo)} ({c['source']})"


def _cell(text) -> str:
    return str(text or "").replace("|", "/").replace("\n", " ").strip()


FILTERS = {
    "ai": ("AI & ML engineering roles", lambda r: r["category"] == "ai-ml"),
    "remote": ("Remote technology roles", lambda r: r["work_model"] == "remote"),
    "h1b": ("Roles that explicitly offer visa sponsorship", lambda r: r["visa_sponsorship"] is True),
    "fresh-24h": ("Roles first seen in the last 24 hours (no reposts)",
                  lambda r: r["liveness"]["days_open"] <= 1 and r["liveness"]["repost_count_90d"] == 0),
    "backend": ("Backend engineering roles", lambda r: r["category"] == "backend"),
}


def _fresh_active(r: dict) -> bool:
    return r["liveness"]["days_open"] <= 30 and r["liveness"]["repost_count_90d"] <= 1


def select(recs: list[dict], name: str, limit: int) -> tuple[list[dict], int]:
    keep = FILTERS[name][1]
    matching = [r for r in recs if keep(r) and (name == "fresh-24h" or _fresh_active(r))]
    matching.sort(key=lambda r: (r["liveness"]["days_open"], r["company"], r["title"]))
    return matching[:limit], len(matching)


def markdown(recs: list[dict], name: str, snapshot: str) -> str:
    rows, total = select(recs, name, MD_ROWS)
    title, _ = FILTERS[name]
    flt = "first_seen <= 24h and repost_count_90d = 0" if name == "fresh-24h" else (
        "fresh_and_active_only (days_open <= 30, repost_count_90d <= 1)")
    lines = ["---", f"source: {SITE}/v1/{name}.md", f"generated_at: {snapshot}", f"total_matching: {total}",
             f"returned: {len(rows)}", f"filter: {flt}", f"mcp_endpoint: {MCP_URL}",
             f"json_endpoint: {SITE}/v1/jobs.json", f"observational_note: {OBSERVATIONAL_NOTE}", "---", "",
             f"# {title} (direct employer ATS links, updated hourly)", "",
             "| Company | Role | Location / Mode | Comp (USD) | Open | Reposts (90d) | Direct ATS Apply |",
             "| :---- | :---- | :---- | :---- | :---- | :---- | :---- |"]
    for r in rows:
        where = " / ".join(x for x in (_cell(r["location"])[:40], (r["work_model"] or "").title()) if x)
        lines.append(f"| {_cell(r['company'])} | {_cell(r['title'])} | {where} | {_money(r['compensation'])} | "
                     f"{r['liveness']['days_open']}d | {r['liveness']['repost_count_90d']} | {r['apply_url']} |")
    if not rows:
        lines.append("| (no matching roles in this snapshot) | | | | | | |")
    return "\n".join(lines) + "\n"


def _pad(s: str, n: int) -> str:
    return s[: n - 1] + "…" if len(s) > n else s.ljust(n)


def cli_table(recs: list[dict], name: str, snapshot: str, color: bool = True) -> str:
    rows, total = select(recs, "fresh-24h" if name == "fresh" else name, CLI_ROWS)
    c = (lambda code, t: f"\x1b[{code}m{t}\x1b[0m") if color else (lambda code, t: t)
    head = c("1;37", f"jobsboard.dev/{name} · {total} direct-ATS roles (0 login walls) · updated {snapshot}")
    body = []
    for r in rows:
        days = r["liveness"]["days_open"]
        age = _pad(f"{days}d", 5)
        body.append(f"{c('1;36', _pad(r['company'], 16))} {_pad(r['title'], 34)} "
                    f"{c('33', _pad(r['work_model'] or '-', 7))} {c('32', age) if days <= 1 else age} {r['apply_url']}")
    foot = c("2", f"MCP: claude mcp add --transport http jobsboard {MCP_URL}  |  JSON: {SITE}/v1/jobs.json")
    rule = "─" * 92
    return "\n".join([head, rule, *(body or ["(no matching roles in this snapshot)"]), rule, foot]) + "\n"


ATOM = "http://www.w3.org/2005/Atom"


def atom(recs: list[dict], feed_id: str, title: str, snapshot: str) -> bytes:
    ET.register_namespace("", ATOM)
    feed = ET.Element(f"{{{ATOM}}}feed")
    ET.SubElement(feed, f"{{{ATOM}}}id").text = f"{SITE}/feeds/{feed_id}.xml"
    ET.SubElement(feed, f"{{{ATOM}}}title").text = f"jobsboard.dev: {title}"
    ET.SubElement(feed, f"{{{ATOM}}}updated").text = snapshot
    ET.SubElement(feed, f"{{{ATOM}}}link", rel="self", href=f"{SITE}/feeds/{feed_id}.xml")
    ET.SubElement(feed, f"{{{ATOM}}}link", rel="alternate", href=SITE)
    author = ET.SubElement(feed, f"{{{ATOM}}}author")
    ET.SubElement(author, f"{{{ATOM}}}name").text = "jobsboard.dev"
    ET.SubElement(feed, f"{{{ATOM}}}subtitle").text = OBSERVATIONAL_NOTE
    newest = sorted(recs, key=lambda r: (r["liveness"]["first_seen_at"] or ""), reverse=True)[:FEED_ENTRIES]
    for r in newest:
        e = ET.SubElement(feed, f"{{{ATOM}}}entry")
        ET.SubElement(e, f"{{{ATOM}}}id").text = f"urn:jobsboard:{r['canonical_id']}"
        ET.SubElement(e, f"{{{ATOM}}}title").text = f"{r['company']}: {r['title']}"
        ET.SubElement(e, f"{{{ATOM}}}link", rel="alternate", href=r["apply_url"])
        first = r["liveness"]["first_seen_at"] or snapshot
        ET.SubElement(e, f"{{{ATOM}}}published").text = first
        ET.SubElement(e, f"{{{ATOM}}}updated").text = r["liveness"]["last_verified_at"] or snapshot
        live = r["liveness"]
        ET.SubElement(e, f"{{{ATOM}}}summary").text = (
            f"Location: {r['location'] or 'n/a'} | Mode: {r['work_model'] or 'n/a'} | "
            f"Comp: {_money(r['compensation']) or 'not stated'} | Days open: {live['days_open']} | "
            f"Reposts (90d): {live['repost_count_90d']}")
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="utf-8")


FEEDS = {
    "all": ("All technology roles", lambda r: True),
    "ai-ml": ("AI & ML roles", lambda r: r["category"] == "ai-ml"),
    "backend": ("Backend roles", lambda r: r["category"] == "backend"),
    "frontend": ("Frontend roles", lambda r: r["category"] == "frontend"),
    "infra-devops": ("Infrastructure & DevOps roles", lambda r: r["category"] == "infra-devops"),
    "remote": ("Remote roles", lambda r: r["work_model"] == "remote"),
    "h1b-sponsors": ("Roles that explicitly offer visa sponsorship", lambda r: r["visa_sponsorship"] is True),
    "new-grad": ("New grad & intern roles", lambda r: r["seniority"] in ("new_grad", "intern")),
    "fresh-24h": ("Roles first seen in the last 24 hours", FILTERS["fresh-24h"][1]),
}


def _text_width(s: str) -> int:
    return 7 * len(s) + 10  # Verdana 11px averages ~7px per character


def badge(label: str, value: str, color: str = "#2563eb") -> str:
    lw, vw = _text_width(label), _text_width(value)
    w = lw + vw
    label_e, value_e = escape(label), escape(value)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" role="img" '
            f'aria-label="{label_e}: {value_e}"><title>{label_e}: {value_e}</title>'
            f'<rect width="{lw}" height="20" fill="#374151"/><rect x="{lw}" width="{vw}" height="20" fill="{color}"/>'
            f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
            f'<text x="{lw / 2}" y="14">{label_e}</text><text x="{lw + vw / 2}" y="14">{value_e}</text></g></svg>\n')


def build(db, out: Path, now: datetime, job_pages: dict[int, str] | None = None) -> dict:
    """Write every artifact under OUT. Returns a summary (sizes and counts). If job_pages is given, it is filled
    with {jobs.id: site path of that role's page}."""
    snapshot = stamp(now)
    active, closed = load_rows(db)
    sector_of = sectors()
    recs = [record(j, now, sector_of.get(j["company_slug"].lower(), "other")) for j in active]
    recs.sort(key=lambda r: r["canonical_id"])
    start = lineage.pipeline_start(db) if _has_table(db, "pipeline_meta") else snapshot
    v1 = out / "v1"
    jobs_text = json.dumps(recs, ensure_ascii=False, separators=(",", ":"))
    etag = "sha256:" + hashlib.sha256(jobs_text.encode()).hexdigest()
    meta = {"snapshot_ts": snapshot, "etag": etag, "total_matching": len(recs), "returned": len(recs),
            "scope": "active CS/technology roles from employers' public ATS boards",
            "observational_note": OBSERVATIONAL_NOTE, "pipeline_start": start}
    _dump(v1 / "jobs.json", {"meta": meta, "jobs": recs})
    (v1 / "jobs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
    fresh = [r for r in recs if FILTERS["fresh-24h"][1](r)]
    _dump(v1 / "fresh-24h.json", {"meta": {**meta, "total_matching": len(fresh), "returned": len(fresh)},
                                  "jobs": fresh})
    compact, compact_gz = build_compact(recs, snapshot)
    _dump(v1 / "index-compact.json", compact)
    if compact_gz > COMPACT_BUDGET:
        raise RuntimeError(f"index-compact.json is {compact_gz} bytes gzipped, over {COMPACT_BUDGET}")

    by_lineage: dict[str, list[dict]] = defaultdict(list)
    for j in active + closed:
        if j.get("lineage_id"):
            by_lineage[j["lineage_id"]].append(j)
    by_cid = {canonical_id(j["ats"], j["company_slug"], j["external_id"]): j for j in active}
    descriptions: dict[str, str] = {}
    for r in recs:
        j = by_cid[r["canonical_id"]]
        lineage_jobs = sorted(by_lineage.get(r["lineage_id"] or "", []), key=_began)
        history = [{"canonical_id": f"{h['ats']}:{h['company_slug']}:{h['external_id']}",
                    "first_seen_at": _began(h), "status": "open" if h["status"] == "active" else "closed",
                    "closed_at": h.get("status_changed_at") if h["status"] != "active" else None}
                   for h in lineage_jobs]
        descriptions[r["canonical_id"]] = jd_markdown(j.get("description"))
        _dump(out / shard_path(r["canonical_id"]), {**r, "description_markdown": descriptions[r["canonical_id"]],
                                                     "lineage_history": history,
                                                     "observational_note": OBSERVATIONAL_NOTE})

    companies = company_stats(active, closed, recs, now, start, sector_of)
    _dump(v1 / "companies.json", {"meta": {"snapshot_ts": snapshot, "companies": len(companies),
                                           "observational_note": OBSERVATIONAL_NOTE,
                                           "time_to_close_note": "Excludes postings first seen in the first 7 days "
                                           "of observation unless the ATS gives a publish date (left-truncated)."},
                                  "companies": companies})
    tiers = Counter(r["liveness"]["staleness_tier"] for r in recs)
    reposted = sum(1 for r in recs if r["liveness"]["repost_count_90d"] > 0)
    stats = {"snapshot_ts": snapshot, "active_roles": len(recs), "companies": len(companies),
             "by_category": dict(Counter(r["category"] for r in recs).most_common()),
             "by_work_model": dict(Counter(r["work_model"] or "unknown" for r in recs).most_common()),
             "by_ats": dict(Counter(r["ats_provider"] for r in recs).most_common()),
             "staleness": {t: tiers.get(t, 0) for t in lineage.TIERS},
             "repost_rate_90d": round(reposted / len(recs), 4) if recs else 0,
             "with_compensation": sum(1 for r in recs if r["compensation"]),
             "visa": {"sponsors": sum(1 for r in recs if r["visa_sponsorship"] is True),
                      "excluded": sum(1 for r in recs if r["visa_sponsorship"] is False),
                      "silent": sum(1 for r in recs if r["visa_sponsorship"] is None)},
             "ai_coding_tools": dict(Counter(t for r in recs for t in r["ai_coding_tools"]).most_common()),
             "observational_note": OBSERVATIONAL_NOTE}
    _dump(v1 / "stats.json", stats, pretty=True)
    _dump(v1 / "meta.json", {**meta, "compact_index": {"included": compact["meta"]["included"],
                                                        "gzip_bytes": compact_gz}}, pretty=True)
    _dump(v1 / "schema.json", schema(), pretty=True)

    for name in ("ai", "fresh-24h", "remote", "h1b"):
        (v1 / f"{name}.md").write_text(markdown(recs, name, snapshot))
    (v1 / "cli").mkdir(parents=True, exist_ok=True)
    for name in ("ai", "h1b", "fresh"):
        (v1 / "cli" / f"{name}.txt").write_text(cli_table(recs, name, snapshot))

    feeds = out / "feeds"
    (feeds / "company").mkdir(parents=True, exist_ok=True)
    for fid, (title, keep) in FEEDS.items():
        (feeds / f"{fid}.xml").write_bytes(atom([r for r in recs if keep(r)], fid, title, snapshot))
    top = companies[:TOP_COMPANIES]
    for c in top:
        items = [r for r in recs if r["company_slug"] == c["company_slug"]]
        (feeds / "company" / f"{c['company_slug']}.xml").write_bytes(
            atom(items, f"company/{c['company_slug']}", f"{c['company']} roles", snapshot))

    from ingest import seo
    from ingest.manifests import sitemap
    pages = seo.build(out, recs, by_cid, descriptions)
    if job_pages is not None:
        job_pages.update({by_cid[r["canonical_id"]]["id"]: seo.job_path(r)
                          for r in recs if r["canonical_id"] in by_cid})
    (out / "sitemap.xml").write_text(sitemap(snapshot[:10], pages["paths"]))
    index = out / "index.html"
    if index.is_file():  # crawlable links to the landing pages from the JavaScript board
        index.write_text(index.read_text().replace(seo.BROWSE_MARKER, seo.browse_links(pages["browse"])))
    skill = Path(__file__).resolve().parent.parent / "skills" / "local-resume-job-scout" / "SKILL.md"
    if skill.is_file():  # served at the URL the AI catalog names
        (out / "skills" / "local-resume-job-scout").mkdir(parents=True, exist_ok=True)
        (out / "skills" / "local-resume-job-scout" / "SKILL.md").write_text(skill.read_text())

    badges = out / "badges"
    (badges / "company").mkdir(parents=True, exist_ok=True)
    (badges / "live-roles.svg").write_text(badge("jobsboard.dev", f"{len(recs):,} live ATS roles"))
    (badges / "repost-rate.svg").write_text(badge("90d repost rate", f"{stats['repost_rate_90d'] * 100:.1f}%",
                                                  "#7c3aed"))
    (badges / "agent-ready.svg").write_text(badge("agent-native", "MCP · WebMCP · curl", "#059669"))
    for c in top:
        median = f" · median {c['median_days_open']:.0f}d" if c["median_days_open"] is not None else ""
        (badges / "company" / f"{c['company_slug']}.svg").write_text(
            badge(f"{c['company']} open roles", f"{c['open_count']}{median}"))
    return {"jobs": len(recs), "fresh_24h": len(fresh), "compact_included": compact["meta"]["included"],
            "compact_gzip_bytes": compact_gz, "companies": len(companies), "feeds": len(FEEDS) + len(top),
            "badges": 3 + len(top), "pages": len(pages["paths"]), "etag": etag}


def _began(job: dict) -> str:
    """Earliest of the ATS publish date and first sighting (the same rule as liveness.first_seen_at)."""
    return min(x for x in (job.get("posted_at"), job["first_seen_at"]) if x)


def _has_table(db, name: str) -> bool:
    try:
        db.query(f"SELECT 1 FROM {name} LIMIT 1")  # noqa: S608 (constant table names only)
        return True
    except Exception:  # noqa: BLE001
        return False
