"""v1/index-compact.json, format 2: every open role in a columnar, dictionary-encoded document.

The Worker (`worker/src/data.ts`) and the browser (`web/assets/webmcp.js`, `web/assets/js/compact.js`) decode it.
Format 1 was one row array per job with full ids and URLs; at ~51 gzip bytes a row it could hold only about half of
the open roles under the 350 KB budget. Format 2 drops what a decoder can rebuild exactly:

  companies  [slug, name, id_prefix, [url templates]]: a job's canonical_id is id_prefix + ext, and its apply_url is
             one of its company's templates with "{x}" replaced by ext (any URL that does not fit is stored whole)
  runs       [[company index, row count], ...]: rows are grouped by company, so no per-row company column
  dict       lookup tables (category, work model, seniority, stack tags, AI tools, location)
  cols       one array per field, all of length n:
    x     ext: an int is a delta from the previous numeric ext of the same company (Greenhouse ids ascend);
          "~" + 22 base64url chars is a lowercase UUID (Ashby, Lever); "=" + text is the whole canonical_id;
          any other string is the ext itself (Workday paths)
    u     int: index into the company's URL templates; string: the whole apply_url
    t     title (<= 120 chars)
    cat, wm, sen, loc   index into dict.*, -1 for none
    visa  1 / 0 / -1 (true / false / not stated)
    lo, hi  compensation min_usd / max_usd, or null
    d     days_open;  r  repost_count_90d  (staleness tier = lineage.staleness(d, r), not stored)
    fs    (generated date - first-seen date in days) - d, null if never seen (almost always 0)
    h     whole hours since first seen - 24 * (d + fs); only for roles first seen in the last HOURS_DAYS days
          (the fresh views use it); null otherwise, and decoders fall back to days_open * 24
    tags, ai  lists of dict indexes, in the record's order (tags capped at TAG_CAP)

decode() is the reference decoder; tests check it returns every role's fields exactly.
"""

from __future__ import annotations

import base64
import gzip
import json
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime

from ingest import lineage
from ingest.lineage import OBSERVATIONAL_NOTE, parse_ts

FORMAT = 2
TAG_CAP = 6
TITLE_CAP = 120
LOC_CAP = 60
HOURS_DAYS = 7
DICTS = ("cat", "wm", "sen", "tags", "ai", "loc")


def _split(cid: str) -> tuple[str, str]:
    ats, slug, ext = cid.split(":", 2)
    return f"{ats}:{slug}:", ext


def _is_uuid(ext: str) -> bool:
    try:
        return len(ext) == 36 and str(uuid.UUID(ext)) == ext
    except ValueError:
        return False


def _uuid_b64(ext: str) -> str:
    return "~" + base64.urlsafe_b64encode(uuid.UUID(ext).bytes).decode().rstrip("=")


def _b64_uuid(s: str) -> str:
    return str(uuid.UUID(bytes=base64.urlsafe_b64decode(s + "==")))


def _template(url: str, ext: str) -> str | None:
    return url.replace(ext, "{x}") if ext and ext in url else None


def row(r: dict, now: datetime | None) -> dict:
    """The fields of one public record that the compact index carries (what decode() returns per job)."""
    comp = r["compensation"] or {}
    live = r["liveness"]
    seen = parse_ts(live["first_seen_at"])
    hours = max(0, int((now - seen).total_seconds() // 3600)) if now and seen else None
    if hours is not None and hours >= 24 * HOURS_DAYS:
        hours = None
    return {"id": r["canonical_id"], "company_slug": r["company_slug"], "company": r["company"],
            "title": r["title"][:TITLE_CAP], "category": r["category"], "work_model": r["work_model"],
            "seniority": r["seniority"], "visa_sponsorship": r["visa_sponsorship"],
            "min_usd": comp.get("min_usd"), "max_usd": comp.get("max_usd"), "days_open": live["days_open"],
            "repost_count_90d": live["repost_count_90d"], "staleness_tier": live["staleness_tier"],
            "stack_tags": r["stack_tags"][:TAG_CAP], "ai_coding_tools": r["ai_coding_tools"],
            "location": (r["location"] or "")[:LOC_CAP], "first_seen": (live["first_seen_at"] or "")[:10],
            "hours_since_first_seen": hours, "apply_url": r["apply_url"]}


def _sort_key(r: dict) -> tuple:
    _, ext = _split(r["canonical_id"])
    numeric = ext.isdigit() and str(int(ext)) == ext
    return (r["company_slug"], 0 if numeric else 1, int(ext) if numeric else 0, ext, r["canonical_id"])


def encode(recs: list[dict], snapshot: str, total_active: int | None = None) -> dict:
    now = parse_ts(snapshot)
    today = now.date() if now else date.today()
    rows = [row(r, now) for r in sorted(recs, key=_sort_key)]

    by_company: dict[str, list[dict]] = defaultdict(list)
    for j in rows:
        by_company[j["company_slug"]].append(j)
    companies: list[list] = []
    cindex: dict[str, int] = {}
    for slug, js in by_company.items():
        prefix = Counter(_split(j["id"])[0] for j in js).most_common(1)[0][0]
        templates = Counter(t for j in js if (t := _template(j["apply_url"], _split(j["id"])[1])))
        cindex[slug] = len(companies)
        companies.append([slug, js[0]["company"], prefix, [t for t, n in templates.most_common() if n > 1]])

    # dictionaries in frequency order, so the common values get the shortest indexes
    freq = {k: Counter() for k in DICTS}
    for j in rows:
        for k, f in (("cat", "category"), ("wm", "work_model"), ("sen", "seniority")):
            if j[f] is not None:
                freq[k][j[f]] += 1
        freq["tags"].update(j["stack_tags"])
        freq["ai"].update(j["ai_coding_tools"])
        freq["loc"][j["location"]] += 1
    dicts = {k: [v for v, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))] for k, c in freq.items()}
    idx = {k: {v: i for i, v in enumerate(vs)} for k, vs in dicts.items()}

    cols: dict[str, list] = {k: [] for k in ("x", "u", "t", "cat", "wm", "sen", "visa", "lo", "hi", "d", "r", "fs",
                                             "h", "tags", "ai", "loc")}
    runs: list[list[int]] = []
    last_num: dict[int, int] = {}
    for j in rows:
        ci = cindex[j["company_slug"]]
        if runs and runs[-1][0] == ci:
            runs[-1][1] += 1
        else:
            runs.append([ci, 1])
        _, _, prefix, templates = companies[ci]
        p, ext = _split(j["id"])
        if p != prefix:
            x: int | str = "=" + j["id"]
        elif ext.isdigit() and str(int(ext)) == ext:
            x = int(ext) - last_num.get(ci, 0)
            last_num[ci] = int(ext)
        elif _is_uuid(ext):
            x = _uuid_b64(ext)
        elif ext.startswith(("~", "=")) or not ext:
            x = "=" + j["id"]
        else:
            x = ext
        cols["x"].append(x)
        t = _template(j["apply_url"], ext) if p == prefix else None
        cols["u"].append(templates.index(t) if t in templates else j["apply_url"])
        cols["t"].append(j["title"])
        cols["cat"].append(idx["cat"].get(j["category"], -1))
        cols["wm"].append(idx["wm"].get(j["work_model"], -1) if j["work_model"] is not None else -1)
        cols["sen"].append(idx["sen"].get(j["seniority"], -1) if j["seniority"] is not None else -1)
        cols["visa"].append({True: 1, False: 0}.get(j["visa_sponsorship"], -1))
        cols["lo"].append(j["min_usd"])
        cols["hi"].append(j["max_usd"])
        cols["d"].append(j["days_open"])
        cols["r"].append(j["repost_count_90d"])
        if j["first_seen"]:
            off = (today - date.fromisoformat(j["first_seen"])).days
            cols["fs"].append(off - j["days_open"])
            cols["h"].append(None if j["hours_since_first_seen"] is None else j["hours_since_first_seen"] - 24 * off)
        else:
            cols["fs"].append(None)
            cols["h"].append(None)
        cols["tags"].append([idx["tags"][s] for s in j["stack_tags"]])
        cols["ai"].append([idx["ai"][s] for s in j["ai_coding_tools"]])
        cols["loc"].append(idx["loc"][j["location"]])
    total = len(rows) if total_active is None else total_active
    return {"v": FORMAT, "encoding": "columnar-dict", "generated_at": snapshot, "n": len(rows),
            "tiers": list(lineage.TIERS), "companies": companies, "runs": runs, "dict": dicts, "cols": cols,
            "meta": {"total_active": total, "included": len(rows), "trimmed": total - len(rows),
                     "observational_note": OBSERVATIONAL_NOTE}}


def decode(doc: dict) -> list[dict]:
    """Reference decoder: the rows of row(), grouped by company (same order as the document)."""
    if doc.get("v") != FORMAT:
        raise ValueError(f"unsupported compact index format {doc.get('v')!r}")
    gen = parse_ts(doc["generated_at"])
    today = gen.date() if gen else date.today()
    c, d = doc["cols"], doc["dict"]
    out: list[dict] = []
    i = 0
    for ci, count in doc["runs"]:
        slug, name, prefix, templates = doc["companies"][ci]
        last = 0
        for _ in range(count):
            x = c["x"][i]
            if isinstance(x, int):
                last += x
                ext, cid = str(last), prefix + str(last)
            elif x.startswith("="):
                cid = x[1:]
                ext = _split(cid)[1]
            elif x.startswith("~"):
                ext = _b64_uuid(x[1:])
                cid = prefix + ext
            else:
                ext, cid = x, prefix + x
            u = c["u"][i]
            url = templates[u].replace("{x}", ext) if isinstance(u, int) else u
            dd, fs = c["d"][i], c["fs"][i]
            if fs is None:
                first_seen, hours = "", None
            else:
                off = fs + dd
                first_seen = date.fromordinal(today.toordinal() - off).isoformat()
                hours = None if c["h"][i] is None else c["h"][i] + 24 * off
            visa = c["visa"][i]
            out.append({"id": cid, "company_slug": slug, "company": name, "title": c["t"][i],
                        "category": d["cat"][c["cat"][i]] if c["cat"][i] >= 0 else None,
                        "work_model": d["wm"][c["wm"][i]] if c["wm"][i] >= 0 else None,
                        "seniority": d["sen"][c["sen"][i]] if c["sen"][i] >= 0 else None,
                        "visa_sponsorship": True if visa == 1 else False if visa == 0 else None,
                        "min_usd": c["lo"][i], "max_usd": c["hi"][i], "days_open": dd, "repost_count_90d": c["r"][i],
                        "staleness_tier": lineage.staleness(dd, c["r"][i]),
                        "stack_tags": [d["tags"][k] for k in c["tags"][i]],
                        "ai_coding_tools": [d["ai"][k] for k in c["ai"][i]],
                        "location": d["loc"][c["loc"][i]], "first_seen": first_seen, "hours_since_first_seen": hours,
                        "apply_url": url})
            i += 1
    return out


def gzip_size(doc: dict) -> int:
    return len(gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), 9))


# ----- format 1 (legacy) -----------------------------------------------------------------------------------------
# Written to v1/index-compact.json until the deployed Worker reads format 2 (ingest/artifacts.py INDEX_FORMAT).
V1_FIELDS = ["id", "c", "t", "cat", "wm", "sen", "visa", "min_usd", "max_usd", "d", "r", "tier", "tags", "ai", "loc",
             "fs", "h", "url"]  # h: whole hours since first seen, at generated_at
_TIER_CODE = {t: i for i, t in enumerate(lineage.TIERS)}


def _v1_row(r: dict, companies: dict[str, int], now: datetime | None) -> list:
    comp = r["compensation"] or {}
    live = r["liveness"]
    seen = parse_ts(live["first_seen_at"])
    hours = max(0, int((now - seen).total_seconds() // 3600)) if now and seen else None
    return [r["canonical_id"], companies[r["company_slug"]], r["title"][:TITLE_CAP], r["category"], r["work_model"],
            r["seniority"], {True: 1, False: 0}.get(r["visa_sponsorship"]), comp.get("min_usd"), comp.get("max_usd"),
            live["days_open"], live["repost_count_90d"], _TIER_CODE[live["staleness_tier"]], r["stack_tags"][:TAG_CAP],
            r["ai_coding_tools"], (r["location"] or "")[:LOC_CAP], (live["first_seen_at"] or "")[:10], hours,
            r["apply_url"]]


def encode_v1(recs: list[dict], snapshot: str, total_active: int | None = None) -> dict:
    names: dict[str, int] = {}
    companies: list[list[str]] = []
    for r in recs:
        if r["company_slug"] not in names:
            names[r["company_slug"]] = len(companies)
            companies.append([r["company_slug"], r["company"]])
    total = len(recs) if total_active is None else total_active
    return {"v": 1, "generated_at": snapshot, "fields": V1_FIELDS, "tiers": list(lineage.TIERS),
            "companies": companies, "jobs": [_v1_row(r, names, parse_ts(snapshot)) for r in recs],
            "meta": {"total_active": total, "included": len(recs), "trimmed": total - len(recs),
                     "order": "non-stalled first, then fewest days open", "observational_note": OBSERVATIONAL_NOTE}}
