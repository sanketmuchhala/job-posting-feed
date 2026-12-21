"""Weekly observational receipts: five static SVG charts, a 1200x630 OG card, and the /stats page.

    uv run python scripts/weekly_stats.py --database-url sqlite:///data/main.db [--archive sqlite:///data/archive.db]
                                          [--out web] [--now 2027-01-03T02:00:00Z]

Reads the SQLite ledger (main database: open jobs + 30 days of closures; the archive adds older closures) and
writes web/stats/index.html, web/stats/charts/*.svg, web/stats/stats.json and web/og/stats-YYYY-Www.{svg,png}.
Deterministic: the same database and --now give byte-identical output. No network.

Every number describes what employers' public ATS boards showed. None of it is a statement about any
employer's intent: a long-open role is often evergreen or multi-headcount hiring.

Palette (validated with the dataviz skill's validate_palette.js, light surface #ffffff): ordinal blue ramp
for the four longevity tiers; categorical slots 1-5 for the tool lines (contrast WARN -> every line is
direct-labelled and every chart has a data table on the page); blue/red diverging pair with a gray zero.
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest.lineage import OBSERVATIONAL_NOTE, parse_ts, staleness, stamp  # noqa: E402
from ingest.public import category as public_category  # noqa: E402
from ingest.public import seniority as public_seniority  # noqa: E402
from ingest.seo import site_footer  # noqa: E402

SITE = "https://jobsboard.dev"
REPO = "sanketmuchhala/jobboard"
DATA_BRANCH_RAW = f"https://raw.githubusercontent.com/{REPO}/snapshots/latest"
BURN_IN_DAYS = 7
MIN_N = 30  # smallest group whose lifespan quartiles are plotted
WEEKS = 12

# ----- palette (dataviz reference instance, light mode) -----
SURFACE, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
TIER_COLORS = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]  # ordinal ramp, validated --ordinal
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]  # categorical slots 1-5
POS, NEG, ZERO = "#257de0", "#ec4647", "#bdbdbd"
NEUTRAL = "#d6d6d6"
FONT = "Geist, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
TIER_KEYS = ["brand_new_7d", "active_8_30d", "extended_31_60d", "evergreen_or_reposted"]
TIER_NAMES = {"brand_new_7d": "New (≤7d)", "active_8_30d": "Active (8–30d)", "extended_31_60d": "Extended (31–60d)",
              "evergreen_or_reposted": "Evergreen / reposted"}
TIER_FROM = {"fresh": "brand_new_7d", "active": "active_8_30d", "extended": "extended_31_60d",
             "evergreen_or_stalled": "evergreen_or_reposted"}
TOOLS = [("claude-code", "Claude Code"), ("cursor", "Cursor"), ("github-copilot", "GitHub Copilot"),
         ("codex", "Codex"), ("mcp", "MCP")]
ATS_PANEL = ["ashby", "greenhouse", "lever"]


@dataclass
class Job:
    company: str
    category: str
    seniority: str | None
    ats: str
    country: str | None
    first_seen: datetime
    posted: datetime | None
    closed: datetime | None
    reposts: int = 0
    comp_source: str | None = None  # "ats" | "description" | None
    min_usd: int | None = None
    visa: bool | None = None
    tools: list[str] = field(default_factory=list)

    @property
    def began(self) -> datetime:
        return min(self.posted, self.first_seen) if self.posted else self.first_seen

    def active_at(self, t: datetime) -> bool:
        return self.first_seen <= t and (self.closed is None or self.closed > t)


# ----- loading -----

def load(db_urls: list[str]) -> tuple[list[Job], datetime | None]:
    from db import store
    from ingest.public import compensation, visa
    jobs: dict[str, Job] = {}
    start = None
    for url in db_urls:
        db = store.DB(url)
        try:
            cols = [c[1] for c in db.query("PRAGMA table_info(jobs)")]
            have = set(cols)
            for row in db.query("SELECT * FROM jobs WHERE classification_status = 'classified'"):
                r = dict(zip(cols, row, strict=True))
                seen = parse_ts(r["first_seen_at"])
                if not seen or r["id"] in jobs:
                    continue
                comp = compensation(r.get("salary_min"), r.get("salary_max"), r.get("salary_currency"),
                                    r.get("salary_period"), r.get("salary_source"))
                jobs[r["id"]] = Job(
                    company=r["company_slug"], category=public_category(r.get("category"), r.get("subcategory")),
                    seniority=public_seniority(r.get("seniority"), r["title"]), ats=r["ats"], country=r.get("country"),
                    first_seen=seen, posted=parse_ts(r.get("posted_at")),
                    closed=parse_ts(r.get("status_changed_at")) if r["status"] != "active" else None,
                    reposts=int(r.get("repost_count_90d") or 0) if "repost_count_90d" in have else 0,
                    comp_source=comp["source"] if comp else None, min_usd=comp["min_usd"] if comp else None,
                    visa=visa(r.get("visa_sponsorship")),
                    tools=json.loads(r.get("ai_coding_tools") or "[]") if "ai_coding_tools" in have else [])
            try:
                rows = db.query("SELECT value FROM pipeline_meta WHERE key = 'pipeline_start'")
                if rows:
                    s = parse_ts(rows[0][0])
                    start = min(start, s) if start and s else (s or start)
            except Exception:  # noqa: BLE001 (older schema)
                pass
        finally:
            db.close()
    if start is None and jobs:
        start = min(j.first_seen for j in jobs.values())
    return list(jobs.values()), start


# ----- metrics (pure) -----

def quantiles(values: list[float]) -> tuple[float, float, float]:
    v = sorted(values)
    if len(v) == 1:
        return v[0], v[0], v[0]
    q = statistics.quantiles(v, n=4, method="inclusive")
    return q[0], statistics.median(v), q[2]


def longevity(jobs: list[Job], now: datetime) -> dict[str, dict[str, int]]:
    out: dict[str, Counter] = defaultdict(Counter)
    for j in jobs:
        if j.active_at(now):
            days = max(0, (now - j.began).days)
            out[j.category][TIER_FROM[staleness(days, j.reposts)]] += 1
    return {cat: {k: c.get(k, 0) for k in TIER_KEYS} for cat, c in out.items()}


def lifespans(jobs: list[Job], start: datetime | None, now: datetime) -> dict[str, list[dict]]:
    """Unbiased time to close: closed postings only, excluding those first seen in the burn-in week (their
    true start is unknown) unless the ATS gave a publish date."""
    burn_in = (start or now) + timedelta(days=BURN_IN_DAYS)
    sample = [j for j in jobs if j.closed and (j.posted is not None or j.first_seen >= burn_in)]

    def group(key) -> list[dict]:
        buckets: dict[str, list[float]] = defaultdict(list)
        for j in sample:
            k = key(j)
            if k:
                buckets[k].append((j.closed - j.began).total_seconds() / 86400)
        rows = []
        for k, v in sorted(buckets.items()):
            if len(v) >= MIN_N:
                p25, med, p75 = quantiles(v)
                rows.append({"group": k, "n": len(v), "p25": round(p25, 1), "median": round(med, 1),
                             "p75": round(p75, 1)})
            else:
                rows.append({"group": k, "n": len(v), "p25": None, "median": None, "p75": None})
        return rows
    return {"seniority": group(lambda j: j.seniority), "category": group(lambda j: j.category)}


def week_ends(now: datetime, weeks: int = WEEKS) -> list[datetime]:
    return [now - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]


def agent_race(jobs: list[Job], now: datetime, start: datetime | None, weeks: int = WEEKS) -> dict:
    """Weekly share of employers with an active role naming each tool. Only weeks after observation began."""
    points = []
    for w in week_ends(now, weeks):
        if start and w < start:
            continue
        active = [j for j in jobs if j.active_at(w)]
        orgs = {j.company for j in active}
        if not orgs:
            continue
        shares: dict[str, float] = {}
        for key, _ in TOOLS:
            naming = {j.company for j in active if key in j.tools}
            shares[key] = round(100 * len(naming) / len(orgs), 2)
            # the same tool as a share of roles: one mention anywhere puts a large employer in the employer share
            shares[f"{key}_roles"] = round(100 * sum(1 for j in active if key in j.tools) / len(active), 2)
        points.append({"week": w.strftime("%G-W%V"), "date": w.strftime("%Y-%m-%d"), "orgs": len(orgs),
                       "roles": len(active), **shares})
    return {"points": points}


def transparency(jobs: list[Job], now: datetime) -> list[dict]:
    rows = []
    for ats in ATS_PANEL:
        us = [j for j in jobs if j.active_at(now) and j.ats == ats and (j.country or "").upper() == "US"]
        n = len(us)

        def pct(k: int, n: int = n) -> float:
            return round(100 * k / n, 1) if n else 0.0
        rows.append({
            "ats": ats, "n": n,
            "comp_ats": pct(sum(1 for j in us if j.comp_source == "ats")),
            "comp_description": pct(sum(1 for j in us if j.comp_source == "description")),
            "comp_none": pct(sum(1 for j in us if j.comp_source is None)),
            "visa_sponsors": pct(sum(1 for j in us if j.visa is True)),
            "visa_excluded": pct(sum(1 for j in us if j.visa is False)),
            "visa_silent": pct(sum(1 for j in us if j.visa is None)),
        })
    return rows


def velocity(jobs: list[Job], now: datetime, start: datetime | None, top: int = 15, min_open: int = 5) -> dict:
    """Net hiring velocity over a constant panel: employers observed continuously for the whole 30 days, so
    newly added employers never inflate the denominator."""
    t0 = now - timedelta(days=30)
    if start is None or start > t0:
        return {"panel": 0, "rows": [], "note": f"The 30-day panel forms once observation has run 30 days"
                f"{' (from ' + (start + timedelta(days=30)).strftime('%Y-%m-%d') + ')' if start else ''}."}
    first: dict[str, datetime] = {}
    for j in jobs:
        first[j.company] = min(first.get(j.company, j.first_seen), j.first_seen)
    panel = {c for c, t in first.items() if t <= t0}
    rows = []
    for c in sorted(panel):
        mine = [j for j in jobs if j.company == c]
        base = sum(1 for j in mine if j.active_at(t0))
        added = sum(1 for j in mine if t0 < j.first_seen <= now)
        closed = sum(1 for j in mine if j.closed and t0 < j.closed <= now)
        if base >= min_open:
            rows.append({"company": c, "open_30d_ago": base, "added_30d": added, "closed_30d": closed,
                         "net_pct": round(100 * (added - closed) / base, 1)})
    rows.sort(key=lambda r: (-abs(r["net_pct"]), r["company"]))
    return {"panel": len(panel), "rows": rows[:top], "note": ""}


def headline(jobs: list[Job], now: datetime) -> dict:
    active = [j for j in jobs if j.active_at(now)]
    n = len(active) or 1
    tiers = Counter(staleness(max(0, (now - j.began).days), j.reposts) for j in active)
    return {"active_roles": len(active), "employers": len({j.company for j in active}),
            "fresh_pct": round(100 * tiers["fresh"] / n, 1),
            "evergreen_pct": round(100 * tiers["evergreen_or_stalled"] / n, 1),
            "repost_pct": round(100 * sum(1 for j in active if j.reposts) / n, 1),
            "pay_pct": round(100 * sum(1 for j in active if j.comp_source) / n, 1)}


# ----- SVG primitives -----

def esc(s) -> str:
    return html.escape(str(s), quote=True)


def svg(w: int, h: int, title: str, desc: str, body: list[str]) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
            f'aria-labelledby="t d" font-family="{esc(FONT)}">\n<title id="t">{esc(title)}</title>\n'
            f'<desc id="d">{esc(desc)}</desc>\n<rect width="{w}" height="{h}" fill="{SURFACE}"/>\n'
            + "\n".join(body) + "\n</svg>\n")


def text(x, y, s, size=12, fill=INK2, anchor="start", weight=400) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{esc(s)}</text>')


def bar(x, y, w, h, fill, tip, round_end=True) -> str:
    """Horizontal bar segment; data end rounded 4px (square join at the baseline)."""
    if w <= 0:
        return ""
    r = min(4, w / 2, h / 2) if round_end else 0
    if r:
        path = (f"M{x:.1f},{y:.1f} h{w - r:.1f} a{r},{r} 0 0 1 {r},{r} v{h - 2 * r:.1f} a{r},{r} 0 0 1 -{r},{r} "
                f"h-{w - r:.1f} z")
        return f'<path d="{path}" fill="{fill}"><title>{esc(tip)}</title></path>'
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" fill="{fill}"><title>{esc(tip)}</title></rect>'


def heading(w, title, sub) -> list[str]:
    return [text(24, 32, title, 16, INK, weight=600), text(24, 52, sub, 12, INK2)]


def legend(x, y, items: list[tuple[str, str]]) -> list[str]:
    out, cx = [], x
    for name, color in items:
        out.append(f'<rect x="{cx}" y="{y - 9}" width="10" height="10" rx="2" fill="{color}"/>')
        out.append(text(cx + 14, y, name, 11, INK2))
        cx += 14 + 6.6 * len(name) + 18
    return out


def empty_note(w, y, note) -> str:
    return text(w / 2, y, note, 13, INK2, "middle")


# ----- charts -----

def chart_longevity(data: dict[str, dict[str, int]]) -> str:
    cats = sorted(data, key=lambda c: (-sum(data[c].values()), c))
    w, row, top, left, right = 860, 30, 92, 130, 70
    h = top + max(1, len(cats)) * row + 40
    body = heading(w, "How long open roles have been visible, by category",
                   "Share of open roles in each longevity tier (public ATS snapshots); n = open roles")
    body += legend(left, 76, [(TIER_NAMES[k], c) for k, c in zip(TIER_KEYS, TIER_COLORS, strict=True)])
    span = w - left - right
    for i, cat in enumerate(cats):
        y = top + i * row
        n = sum(data[cat].values())
        body.append(text(left - 10, y + 15, cat, 12, INK, "end"))
        x = left
        for k, color in zip(TIER_KEYS, TIER_COLORS, strict=True):
            seg = span * data[cat][k] / n if n else 0
            last = k == TIER_KEYS[-1] or all(data[cat][kk] == 0 for kk in TIER_KEYS[TIER_KEYS.index(k) + 1:])
            body.append(bar(x, y + 4, max(0, seg - 2), 18, color,
                            f"{cat} · {TIER_NAMES[k]}: {data[cat][k]} of {n} ({100 * data[cat][k] / n:.0f}%)",
                            round_end=last))
            x += seg
        body.append(text(w - right + 8, y + 17, f"n={n}", 11, INK2))
    if not cats:
        body.append(empty_note(w, top + 20, "No open roles in this snapshot"))
    return svg(w, h, "Longevity breakdown by category", OBSERVATIONAL_NOTE, body)


def chart_lifespan(data: dict[str, list[dict]]) -> str:
    rows = [("Seniority", None)] + [(r["group"], r) for r in data["seniority"]] + \
           [("Category", None)] + [(r["group"], r) for r in data["category"]]
    w, row, top, left, right = 860, 26, 80, 130, 90
    h = top + len(rows) * row + 48
    vals = [r[k] for _, r in rows if r and r["p75"] is not None for k in ("p75",)]
    hi = max(vals + [14]) * 1.1
    span = w - left - right
    sx = lambda v: left + span * v / hi  # noqa: E731
    body = heading(w, "Median observed days from first seen to removal",
                   f"Dot = median, line = 25th–75th percentile; first-week postings excluded unless the ATS "
                   f"dated them; "
                   f"groups with n < {MIN_N} not plotted")
    for t in range(0, int(hi) + 1, max(7, int(hi / 6) // 7 * 7 or 7)):
        x = sx(t)
        body.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{h - 40}" stroke="{GRID}" stroke-width="1"/>')
        body.append(text(x, h - 24, f"{t}d", 11, INK2, "middle"))
    if not data["seniority"] and not data["category"]:
        body.append(empty_note(w, top + 40, "No closed postings past the first observation week yet; "
                                             "this chart fills in as roles close"))
        return svg(w, top + 80, "Median lifespan of closed postings", OBSERVATIONAL_NOTE, body)
    for i, (name, r) in enumerate(rows):
        y = top + i * row + 13
        if r is None:
            body.append(text(24, y + 4, name, 12, INK, weight=600))
            continue
        body.append(text(left - 10, y + 4, name, 12, INK, "end"))
        if r["median"] is None:
            body.append(text(left, y + 4, f"n={r['n']} (too few closed postings to plot)", 11, INK2))
            continue
        tip = f"{name}: median {r['median']}d, IQR {r['p25']}–{r['p75']}d, n={r['n']}"
        body.append(f'<line x1="{sx(r["p25"]):.1f}" y1="{y}" x2="{sx(r["p75"]):.1f}" y2="{y}" stroke="{SERIES[0]}" '
                    f'stroke-width="2" stroke-linecap="round"><title>{esc(tip)}</title></line>')
        body.append(f'<circle cx="{sx(r["median"]):.1f}" cy="{y}" r="5" fill="{SERIES[0]}" stroke="{SURFACE}" '
                    f'stroke-width="2"><title>{esc(tip)}</title></circle>')
        body.append(text(w - right + 8, y + 4, f"{r['median']}d · n={r['n']}", 11, INK2))
    return svg(w, h, "Median lifespan of closed postings", OBSERVATIONAL_NOTE, body)


def chart_agent_race(data: dict) -> str:
    pts = data["points"]
    w, h, left, right, top, bottom = 860, 380, 60, 130, 80, 50
    body = heading(w, "Employers naming AI coding tools in open job descriptions",
                   "Weekly share of employers with at least one open role that names the tool")
    if not pts:
        body.append(empty_note(w, h / 2, "No weekly observations yet"))
        return svg(w, h, "Coding agent mentions", OBSERVATIONAL_NOTE, body)
    hi = max([p[k] for p in pts for k, _ in TOOLS] + [1]) * 1.15
    xs = lambda i: left + (w - left - right) * (i / max(1, len(pts) - 1))  # noqa: E731
    ys = lambda v: top + (h - top - bottom) * (1 - v / hi)  # noqa: E731
    step = max(1.0, round(hi / 4))
    v = 0.0
    while v <= hi:
        body.append(f'<line x1="{left}" y1="{ys(v):.1f}" x2="{w - right}" y2="{ys(v):.1f}" stroke="{GRID}"/>')
        body.append(text(left - 8, ys(v) + 4, f"{v:g}%", 11, INK2, "end"))
        v += step
    for i, p in enumerate(pts):
        if i % max(1, len(pts) // 6) == 0 or i == len(pts) - 1:
            body.append(text(xs(i), h - bottom + 20, p["date"][5:], 11, INK2, "middle"))
    ends = []
    for (key, name), color in zip(TOOLS, SERIES, strict=True):
        coords = " ".join(f"{xs(i):.1f},{ys(p[key]):.1f}" for i, p in enumerate(pts))
        if len(pts) > 1:
            body.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="2" '
                        f'stroke-linejoin="round" stroke-linecap="round"/>')
        for i, p in enumerate(pts):
            body.append(f'<circle cx="{xs(i):.1f}" cy="{ys(p[key]):.1f}" r="4" fill="{color}" stroke="{SURFACE}" '
                        f'stroke-width="2"><title>'
                        f'{esc(f"{name}, week of {p["date"]}: {p[key]}% of {p["orgs"]} employers")}'
                        f'</title></circle>')
        ends.append([ys(pts[-1][key]), name, pts[-1][key]])
    ends.sort()
    for i in range(1, len(ends)):  # keep end labels at least 14px apart
        ends[i][0] = max(ends[i][0], ends[i - 1][0] + 14)
    for y, name, val in ends:
        body.append(text(w - right + 10, y + 4, f"{name} {val:g}%", 11, INK))
    return svg(w, h, "AI coding tool mentions over time", OBSERVATIONAL_NOTE, body)


def chart_transparency(rows: list[dict]) -> str:
    w, row, top, left = 900, 34, 104, 160
    h = top + len(rows) * row + 40
    half = (w - left - 80) / 2
    body = heading(w, "Pay and visa transparency in U.S. roles, by ATS",
                   "Share of open U.S. roles: stated pay (structured ATS field vs. job text) and stated visa policy")
    body.append(text(left, 80, "Pay stated", 12, INK, weight=600))
    body.append(text(left + half + 40, 80, "Visa sponsorship stated", 12, INK, weight=600))
    body += legend(left, 96, [("ATS field", SERIES[0]), ("Job text", SERIES[1]), ("Not stated", NEUTRAL)])
    body += legend(left + half + 40, 96, [("Sponsors", SERIES[0]), ("Excludes", SERIES[1]), ("Silent", NEUTRAL)])
    for i, r in enumerate(rows):
        y = top + 8 + i * row
        body.append(text(left - 10, y + 13, f"{r['ats'].title()} (n={r['n']})", 12, INK, "end"))
        for x0, parts in ((left, [("comp_ats", "ATS field", SERIES[0]), ("comp_description", "Job text", SERIES[1]),
                                   ("comp_none", "Not stated", NEUTRAL)]),
                          (left + half + 40, [("visa_sponsors", "Sponsors", SERIES[0]),
                                              ("visa_excluded", "Excludes", SERIES[1]),
                                              ("visa_silent", "Silent", NEUTRAL)])):
            x = x0
            for j, (k, name, color) in enumerate(parts):
                seg = (half - 80) * r[k] / 100
                body.append(bar(x, y, max(0, seg - 2), 18, color, f"{r['ats']} · {name}: {r[k]}% of {r['n']}",
                                round_end=j == len(parts) - 1))
                x += seg
            stated = r[parts[0][0]] + r[parts[1][0]]
            body.append(text(x0 + half - 72, y + 13, f"{stated:.0f}% stated", 11, INK2))
    return svg(w, h, "Pay and visa transparency", OBSERVATIONAL_NOTE, body)


def chart_velocity(data: dict) -> str:
    rows = data["rows"]
    w, row, top = 860, 26, 84
    h = top + max(1, len(rows)) * row + 40
    body = heading(w, "Net change in open roles over 30 days (constant employer panel)",
                   f"(added − closed) ÷ open 30 days ago; panel = {data['panel']} employers observed the whole period")
    if not rows:
        body.append(empty_note(w, top + 30, data.get("note") or "No employer qualifies yet"))
        return svg(w, h, "Net hiring velocity", OBSERVATIONAL_NOTE, body)
    cx, half = w / 2 + 40, (w / 2 - 170)
    hi = max(abs(r["net_pct"]) for r in rows) or 1
    body.append(f'<line x1="{cx}" y1="{top - 4}" x2="{cx}" y2="{h - 36}" stroke="{ZERO}" stroke-width="1"/>')
    body.append(text(cx, h - 20, "0%", 11, INK2, "middle"))
    for i, r in enumerate(rows):
        y = top + i * row
        v = r["net_pct"]
        length = half * abs(v) / hi
        tip = (f"{r['company']}: {v:+}% (added {r['added_30d']}, closed {r['closed_30d']}, "
               f"open 30d ago {r['open_30d_ago']})")
        body.append(text(170, y + 14, r["company"], 12, INK, "end"))
        if v >= 0:
            body.append(bar(cx + 1, y + 3, length, 16, POS, tip))
            body.append(text(cx + length + 8, y + 15, f"{v:+.0f}%  +{r['added_30d']}/−{r['closed_30d']}", 11, INK2))
        else:
            path_x = cx - 1 - length
            body.append(bar(path_x, y + 3, length, 16, NEG, tip, round_end=False).replace(
                "<rect", '<rect rx="0"', 1))
            body.append(text(path_x - 8, y + 15, f"{v:+.0f}%  +{r['added_30d']}/−{r['closed_30d']}", 11, INK2, "end"))
    return svg(w, h, "Net hiring velocity", OBSERVATIONAL_NOTE, body)


def og_card(week: str, hl: dict) -> str:
    w, h = 1200, 630
    body = [f'<rect width="{w}" height="{h}" fill="#0f1115"/>',
            text(72, 110, "jobsboard.dev/stats", 30, "#9aa4b2", weight=500),
            text(72, 180, f"Weekly hiring receipts · {week}", 52, "#ffffff", weight=600)]
    tiles = [(f"{hl['active_roles']:,}", "open tech roles"), (f"{hl['fresh_pct']:g}%", "first seen this week"),
             (f"{hl['pay_pct']:g}%", "state pay"), (f"{hl['evergreen_pct']:g}%", "open 60+ days or reposted")]
    for i, (big, small) in enumerate(tiles):
        x = 72 + i * 270
        body.append(text(x, 340, big, 64, "#ffffff", weight=600))
        body.append(text(x, 385, small, 24, "#9aa4b2"))
    body.append(text(72, 520, f"{hl['employers']:,} employers · direct ATS links · no login walls", 26, "#c7cdd6"))
    body.append(text(72, 570, "Observations of public ATS snapshots, not statements about employer intent.", 20,
                     "#7d8796"))
    return svg(w, h, f"jobsboard.dev weekly stats {week}", OBSERVATIONAL_NOTE, body)


def rasterize(svg_path: Path, png_path: Path) -> bool:
    exe = shutil.which("rsvg-convert")
    if not exe:
        print(f"note: rsvg-convert not found; {png_path.name} not written (install librsvg2-bin; CI does)",
              file=sys.stderr)
        return False
    subprocess.run([exe, "-w", "1200", "-h", "630", "-o", str(png_path), str(svg_path)], check=True)
    return True


# ----- page -----

def table(headers: list[str], rows: list[list]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc('—' if c is None else c)}</td>" for c in r) + "</tr>" for r in rows)
    if not rows:
        body = f'<tr><td colspan="{len(headers)}">No rows yet: this needs more weeks of observation.</td></tr>'
    return (f'<details><summary>Data table</summary><div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{body}</tbody></table></div></details>')


def page(week: str, generated: str, hl: dict, stats: dict, og_png: str) -> str:
    lon, life, race, tr, vel = (stats[k] for k in ("longevity", "lifespan", "agent_race", "transparency", "velocity"))
    sections = [
        ("longevity-breakdown", "Longevity by category",
         table(["Category", *[TIER_NAMES[k] for k in TIER_KEYS]],
               [[c, *[v[k] for k in TIER_KEYS]] for c, v in sorted(lon.items())])),
        ("median-lifespan", "Median lifespan",
         table(["Group", "n", "25th pct (days)", "Median (days)", "75th pct (days)"],
               [[r["group"], r["n"], r["p25"], r["median"], r["p75"]] for r in life["seniority"] + life["category"]])),
        ("coding-agent-race", "AI coding tools",
         table(["Week", "Employers", "Roles", *[f"{n} (employers / roles)" for _, n in TOOLS]],
               [[p["week"], p["orgs"], p.get("roles", "—"),
                 *[f"{p[k]}% / {p.get(k + '_roles', '—')}%" for k, _ in TOOLS]] for p in race["points"]])),
        ("pay-visa-transparency", "Pay and visa transparency",
         table(["ATS", "n (U.S.)", "Pay: ATS field", "Pay: job text", "Pay: not stated", "Sponsors", "Excludes",
                "Silent"],
               [[r["ats"], r["n"], r["comp_ats"], r["comp_description"], r["comp_none"], r["visa_sponsors"],
                 r["visa_excluded"], r["visa_silent"]] for r in tr])),
        ("net-hiring-velocity", "Net hiring velocity",
         table(["Employer", "Open 30d ago", "Added", "Closed", "Net %"],
               [[r["company"], r["open_30d_ago"], r["added_30d"], r["closed_30d"], r["net_pct"]]
                for r in vel["rows"]])),
    ]
    figs = "\n".join(
        f'<section class="chart"><h2>{esc(t)}</h2><img src="charts/{slug}.svg" alt="{esc(t)} chart" loading="lazy" '
        f'width="860"><p class="meta"><a href="charts/{slug}.svg">SVG</a></p>{tbl}</section>'
        for slug, t, tbl in sections)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Weekly hiring receipts {esc(week)} · jobsboard.dev</title>
  <meta name="description" content="{hl['active_roles']:,} open tech roles from {hl['employers']:,} employers' own ATS
    boards: longevity, lifespans, AI coding tools, pay and visa transparency.">
  <link rel="canonical" href="{SITE}/stats/">
  <meta property="og:title" content="jobsboard.dev weekly hiring receipts · {esc(week)}">
  <meta property="og:url" content="{SITE}/stats/">
  <meta property="og:image" content="{SITE}/og/{esc(og_png)}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:image" content="{SITE}/og/{esc(og_png)}">
  <script src="../assets/theme.js"></script>
  <link rel="stylesheet" href="../assets/styles.css">
  <style>
    .stats-page main {{ max-width: 900px; }}
    .stats-page h1 {{ margin: 0 0 12px; font-size: 28px; font-weight: 500; letter-spacing: -.035em; line-height: 1.2; }}
    .stats-page main > p {{ color: var(--text-secondary); max-width: 720px; line-height: 1.6; }}
    .stats-page h2 {{ font-size: 18px; font-weight: 600; margin: 0 0 12px; }}
    .tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px;
      margin: 24px 0 8px; }}
    .tile {{ padding: 16px; border: 1px solid var(--border); border-radius: var(--radius);
      background: var(--surface); font-size: 13px; color: var(--text-secondary); }}
    .tile b {{ display: block; font-size: 26px; font-weight: 600; color: var(--text); letter-spacing: -.02em; }}
    .chart {{ margin: 40px 0; }}
    .chart img {{ display: block; width: 100%; height: auto; border-radius: var(--radius); background: #fff;
      border: 1px solid var(--border); }}
    .chart details {{ margin-top: 6px; font-size: 13px; }}
    .chart summary {{ cursor: pointer; color: var(--text-secondary); }}
    .chart .table-wrap {{ overflow-x: auto; }}
    .chart table {{ border-collapse: collapse; font-size: 12px; margin-top: 8px; font-variant-numeric: tabular-nums; }}
    .chart th, .chart td {{ border-bottom: 1px solid var(--border); padding: 4px 10px; text-align: left; }}
    .meta {{ font-size: 12px; margin: 6px 0 0; }}
    .method ul {{ padding-left: 20px; color: var(--text-secondary); line-height: 1.6; }}
  </style>
</head>
<body class="stats-page">
  <div class="page">
    <header class="site-header">
      <div class="site-brand"><a class="site-title" href="/">Job board</a></div>
      <nav class="header-actions" aria-label="Links">
        <a class="nav-link" href="/">Search</a>
        <a class="nav-link" href="/roles/">Browse</a>
        <a class="nav-link" href="./" aria-current="page">Stats</a>
        <a class="nav-link" href="/spec/">For employers</a>
      </nav>
    </header>
    <main id="main">
      <p class="eyebrow">Week {esc(week)} · generated {esc(generated)}</p>
      <h1>Weekly hiring receipts</h1>
      <p>What employers' own public ATS boards showed this week, across {hl['employers']:,} employers.
         {esc(OBSERVATIONAL_NOTE)}
         A role open for months is often evergreen or multi-headcount hiring; nothing here judges any employer.</p>
      <div class="tiles">
        <div class="tile"><b>{hl['active_roles']:,}</b>open tech roles</div>
        <div class="tile"><b>{hl['fresh_pct']:g}%</b>new in the last 7 days</div>
        <div class="tile"><b>{hl['pay_pct']:g}%</b>state pay</div>
        <div class="tile"><b>{hl['repost_pct']:g}%</b>have a repost in 90 days</div>
      </div>
      {figs}
      <section class="method">
        <h2>Method</h2>
        <ul>
          <li>Source: active CS/technology roles (deterministic classifier) from Greenhouse, Lever, Ashby, Workday and
            other public ATS APIs, collected hourly. Days open = now − the earlier of the ATS publish date and first
            sighting.</li>
          <li>Lifespans use closed postings only and exclude those first seen in the first {BURN_IN_DAYS} days of
            observation
            unless the ATS dated them (their true start is unknown: left truncation).</li>
          <li>Velocity uses a constant panel: only employers observed for the whole 30 days, so adding employers never
            changes the denominator.</li>
          <li>AI tool mentions: whole-word matches with context rules (e.g. "SQL cursor" is not Cursor; MCP needs an
            AI context).</li>
        </ul>
        <p>Data: <a href="stats.json">stats.json</a> · weekly snapshots
          <a href="{DATA_BRANCH_RAW}/jobs.parquet">jobs.parquet</a> and
          <a href="{DATA_BRANCH_RAW}/jobs.csv.gz">jobs.csv.gz</a>
          (CC-BY-4.0; queryable in the browser with DuckDB-WASM).</p>
      </section>
    </main>
{site_footer()}
  </div>
</body>
</html>
"""


def digest(stats: dict) -> str:
    """Short Markdown digest for the workflow summary and the snapshots branch (ready to adapt for a post)."""
    hl, race = stats["headline"], stats["agent_race"]["points"]
    lines = [f"# jobsboard.dev weekly receipts · {stats['week']}", "",
             f"- {hl['active_roles']:,} open tech roles across {hl['employers']:,} employers' own ATS boards",
             f"- {hl['fresh_pct']:g}% first seen in the last 7 days; "
             f"{hl['evergreen_pct']:g}% open 60+ days or reposted",
             f"- {hl['pay_pct']:g}% state pay (all regions)"]
    if race:
        last = race[-1]
        top = sorted(((last[k], n) for k, n in TOOLS), reverse=True)[:3]
        lines.append("- Employers naming AI coding tools: " + ", ".join(f"{n} {v:.0f}%" for v, n in top))
    for r in stats["transparency"]:
        if r["n"]:
            lines.append(f"- {r['ats'].title()} U.S. roles stating pay: {r['comp_ats'] + r['comp_description']:.0f}% "
                         f"(n={r['n']})")
    lines += ["", f"Charts and method: {SITE}/stats/", "", f"_{OBSERVATIONAL_NOTE}_", ""]
    return "\n".join(lines)


def build(jobs: list[Job], start: datetime | None, now: datetime, out: Path, png: bool = True) -> dict:
    week = now.strftime("%G-W%V")
    stats = {"week": week, "generated_at": stamp(now), "pipeline_start": stamp(start) if start else None,
             "observational_note": OBSERVATIONAL_NOTE, "headline": headline(jobs, now),
             "longevity": longevity(jobs, now), "lifespan": lifespans(jobs, start, now),
             "agent_race": agent_race(jobs, now, start), "transparency": transparency(jobs, now),
             "velocity": velocity(jobs, now, start)}
    charts = out / "stats" / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    (charts / "longevity-breakdown.svg").write_text(chart_longevity(stats["longevity"]))
    (charts / "median-lifespan.svg").write_text(chart_lifespan(stats["lifespan"]))
    (charts / "coding-agent-race.svg").write_text(chart_agent_race(stats["agent_race"]))
    (charts / "pay-visa-transparency.svg").write_text(chart_transparency(stats["transparency"]))
    (charts / "net-hiring-velocity.svg").write_text(chart_velocity(stats["velocity"]))
    og_dir = out / "og"
    og_dir.mkdir(parents=True, exist_ok=True)
    og_svg = og_dir / f"stats-{week}.svg"
    og_svg.write_text(og_card(week, stats["headline"]))
    og_png = og_dir / f"stats-{week}.png"
    stats["og_png"] = rasterize(og_svg, og_png) if png else False
    (out / "stats" / "digest.md").write_text(digest(stats))
    (out / "stats" / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n")
    (out / "stats" / "index.html").write_text(page(week, stamp(now), stats["headline"], stats, og_png.name))
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--archive", help="archive database URL (older closures for lifespans)")
    ap.add_argument("--out", type=Path, default=Path("web"))
    ap.add_argument("--now", help="ISO-8601 UTC time (default: now)")
    ap.add_argument("--no-png", action="store_true")
    a = ap.parse_args(argv)
    now = parse_ts(a.now) if a.now else datetime.now(UTC).replace(microsecond=0)
    jobs, start = load([a.database_url] + ([a.archive] if a.archive else []))
    stats = build(jobs, start, now, a.out, png=not a.no_png)
    print(json.dumps({"week": stats["week"], **stats["headline"], "og_png": stats["og_png"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
