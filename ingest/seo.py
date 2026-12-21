"""Crawlable HTML for search engines, written next to the site by `python -m ingest.export`.

The board itself is one JavaScript page, so a crawler sees none of its roles. This module writes plain HTML that
needs no script:

  jobs/                              every employer, with links to its page
  jobs/{company}/                    one employer's open roles
  jobs/{company}/{title}-{hash}/     one role: description, facts, Schema.org JobPosting JSON-LD, apply link
  roles/{facet}/                     roles by category, work model, visa, level and country
  404.html                           shown for a role that has closed (its page is gone on the next deploy)

Scope is the artifacts' scope: active CS/technology roles. A page exists only while its role is open, so a closed
role drops out of the site and the sitemap on the next deploy. Language stays observational (AGENTS.md rule 5):
days open and repost counts are reported as what the public ATS snapshots showed, never as a judgement.
"""

from __future__ import annotations

import functools
import hashlib
import html
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from ingest.enrich.location import COUNTRIES

SITE = "https://jobsboard.dev"
LIST_LIMIT = 200  # roles listed on one landing page (freshest first); the rest are a click away on the board
MIN_FACET = 5  # a landing page with fewer roles than this would be thin, so it is not written
MIN_COUNTRY = 10
RELATED = 6
BROWSE_MARKER = "<!-- seo-browse -->"
GITHUB = "https://github.com/sanketmuchhala/jobboard"
GLAMA = "https://glama.ai/mcp/connectors/dev.jobsboard/jobs"
POPULAR_LIMIT = 8  # landing pages listed in the home page footer's "Popular" column
# One footer for every page (board, import, spec, stats, job and landing pages): grouped columns instead of
# one long run of links. web/index.html, web/import.html and web/spec/index.html carry the same links as
# static HTML; tests/test_footer.py keeps them in step with this table.
FOOTER_GROUPS: dict[str, list[tuple[str, str]]] = {
    "Jobs": [("/", "Search all jobs"), ("/roles/", "Browse by role"), ("/jobs/", "By employer"),
             ("/stats/", "Weekly stats")],
    "Data &amp; agents": [("/v1/jobs.json", "JSON API"), ("/feeds/all.xml", "Atom feeds"),
                          ("/mcp/server-card", "MCP server"), ("/llms.txt", "llms.txt"),
                          ("/import.html", "Import &amp; CLI")],
    "About": [("/about/", "Crawler &amp; contact"), ("/spec/", "For employers"), (GITHUB, "GitHub"),
              (GLAMA, "Glama MCP directory")],
}
FOOTER_MESSAGE = "Jobs straight from employers' career sites. Apply links go directly to the company."
FOOTER_NOTE = ("Days open and repost counts are observations of public ATS snapshots, not statements about "
               "employer intent.")

CATEGORY_LABELS = {"ai-ml": "AI & ML", "backend": "Backend", "frontend": "Frontend", "fullstack": "Full-stack",
                   "infra-devops": "Infrastructure & DevOps", "security": "Security", "data": "Data",
                   "mobile": "Mobile"}
WORK_LABELS = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site"}
SENIORITY_LABELS = {"intern": "Internship", "new_grad": "New grad", "junior": "Junior", "mid": "Mid-level",
                    "senior": "Senior", "staff": "Staff", "principal": "Principal", "manager": "Manager",
                    "director": "Director"}
COUNTRY_NAMES = {"US": "the United States", "GB": "the United Kingdom", "NL": "the Netherlands",
                 "AE": "the United Arab Emirates", "PH": "the Philippines", "CZ": "the Czech Republic"}
PERIOD_UNIT = {"year": "YEAR", "annual": "YEAR", "yearly": "YEAR", "month": "MONTH", "monthly": "MONTH",
               "week": "WEEK", "weekly": "WEEK", "day": "DAY", "daily": "DAY", "hour": "HOUR", "hourly": "HOUR"}


def slugify(text: str, limit: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:limit].rstrip("-") or "role"


def company_key(rec: dict) -> str:
    return slugify(rec["company_slug"], 80)


def job_path(rec: dict) -> str:
    """Site path of a role's page. The hash keeps two roles with the same title at one employer apart."""
    h = hashlib.sha256(rec["canonical_id"].encode()).hexdigest()[:8]
    return f"/jobs/{company_key(rec)}/{slugify(rec['title'])}-{h}/"


def country_name(code: str) -> str:
    if code in COUNTRY_NAMES:
        return COUNTRY_NAMES[code]
    names = COUNTRIES.get(code)
    return names[0].title() if names else code


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


LOGOS = Path(__file__).resolve().parent.parent / "web" / "assets" / "logos"  # written by scripts/fetch_logos.py


@functools.cache
def logo_path(key: str) -> str:
    """Site path of an employer's committed logo, or "" when there is none (the page then shows its initial)."""
    return f"/assets/logos/{key}.png" if (LOGOS / f"{key}.png").is_file() else ""


def hue(name: str) -> int:
    """Tile colour for an initial. web/assets/js/logos.js computes the same number, so a company's tile is the
    same colour on the board and on its pages."""
    return sum((i + 1) * ord(c) for i, c in enumerate(name)) % 360


def logo_tile(company: str, logo: str = "", size: str = "") -> str:
    """The employer's logo from this site, or its initial on a colour picked from the name. No third-party
    request and no broken image: a missing logo never reaches the page."""
    cls = "logo-tile" + (" logo-" + size if size else "") + (" has-logo" if logo else "")
    if logo:
        return (f'<span class="{cls}"><img src="{esc(logo)}" alt="{esc(company)} logo" width="128" height="128" '
                f'decoding="async"></span>')
    initial = esc((re.sub(r"[^A-Za-z0-9]", "", company) or "?")[0].upper())
    return f'<span class="{cls}" style="--hue:{hue(company)}" aria-hidden="true"><span>{initial}</span></span>'


def _inline(text: str) -> str:
    """Escape, then turn bare http(s) URLs into links that pass no ranking credit."""
    out = esc(text)
    return re.sub(r"https?://[^\s<>&\"']+", lambda m: f'<a href="{m.group(0)}" rel="nofollow noopener">'
                  f"{m.group(0)}</a>", out)


def _is_heading(block: str) -> bool:
    """ATS descriptions arrive as plain text, so section titles ("About the team", "What you'll do:") are lines
    of their own: short, one line, and not ending like a sentence."""
    return ("\n" not in block and 2 <= len(block) <= 60 and len(block.split()) <= 8
            and not re.search(r"[.!?,;]$", block) and block[0].isupper())


def md_to_html(markdown: str) -> str:
    """The description Markdown that ingest.public.jd_markdown writes (paragraphs and "- " bullets) as HTML."""
    parts, bullets = [], []
    for block in (markdown or "").split("\n\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith("- "):
            bullets.append(f"<li>{_inline(block[2:])}</li>")
            continue
        if bullets:
            parts.append("<ul>" + "".join(bullets) + "</ul>")
            bullets = []
        if _is_heading(block):
            parts.append(f"<h3>{_inline(block.rstrip(':'))}</h3>")
        else:
            parts.append(f"<p>{_inline(block)}</p>")
    if bullets:
        parts.append("<ul>" + "".join(bullets) + "</ul>")
    return "\n".join(parts)


def money(comp: dict | None) -> str:
    if not comp or comp.get("min") is None:
        return ""
    cur = comp.get("currency") or ""
    lo, hi = comp["min"], comp.get("max")
    rng = f"{lo:,.0f}" if hi in (None, lo) else f"{lo:,.0f}–{hi:,.0f}"
    period = comp.get("period") if comp.get("period") not in (None, "unknown") else ""
    return " ".join(x for x in (cur, rng, f"per {period}" if period else "") if x)


def _date(ts: str | None) -> str:
    return (ts or "")[:10]


def job_posting(rec: dict, row: dict, description_html: str) -> dict | None:
    """Schema.org JobPosting for one role, or None when the record lacks the location Google requires.

    Only facts the ATS gave are included: no guessed employment type, no invented expiry date.
    """
    remote = rec["work_model"] == "remote"
    country = rec.get("country") or row.get("country")
    city, region = row.get("city"), row.get("region")
    if not country and not city:
        return None
    doc: dict = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": rec["title"],
        "description": description_html or esc(rec["title"]),
        "datePosted": _date(rec["liveness"]["first_seen_at"]),
        "hiringOrganization": {"@type": "Organization", "name": rec["company"]},
        "identifier": {"@type": "PropertyValue", "name": rec["company"], "value": rec["canonical_id"]},
        "directApply": False,
        "url": SITE + job_path(rec),
    }
    if remote:
        doc["jobLocationType"] = "TELECOMMUTE"
        if country:
            doc["applicantLocationRequirements"] = {"@type": "Country",
                                                     "name": country_name(country).removeprefix("the ")}
    if not remote or city:
        address = {"@type": "PostalAddress"}
        if city:
            address["addressLocality"] = city
        if region:
            address["addressRegion"] = region
        if country:
            address["addressCountry"] = country
        doc["jobLocation"] = {"@type": "Place", "address": address}
    if rec["seniority"] == "intern":
        doc["employmentType"] = "INTERN"
    comp = rec.get("compensation") or {}
    unit = PERIOD_UNIT.get(str(comp.get("period") or "").lower())
    if comp.get("min") is not None and comp.get("currency") and unit:
        value = {"@type": "QuantitativeValue", "unitText": unit, "minValue": comp["min"]}
        if comp.get("max") is not None:
            value["maxValue"] = comp["max"]
        doc["baseSalary"] = {"@type": "MonetaryAmount", "currency": comp["currency"], "value": value}
    return doc


def _ld(obj: dict) -> str:
    # "</" inside JSON-LD would close the script element early.
    return ('<script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + "</script>")


def breadcrumbs(items: list[tuple[str, str]]) -> dict:
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": name, "item": SITE + path}
                                for i, (name, path) in enumerate(items, 1)]}


def page(title: str, description: str, path: str, body: str, ld: list[dict] = (), robots: str = "") -> str:
    canonical = SITE + path
    meta_robots = f'\n  <meta name="robots" content="{robots}">' if robots else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">{meta_robots}
  <link rel="canonical" href="{canonical}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="jobsboard.dev">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{canonical}">
  <meta name="twitter:card" content="summary">
  <script src="/assets/theme.js"></script>
  <link rel="stylesheet" href="/assets/styles.css">
  {"".join(_ld(x) for x in ld)}
</head>
<body>
  <div class="page page-wide">
    <header class="site-header">
      <div class="site-brand"><a class="site-title" href="/">Job board</a></div>
      <nav class="header-actions" aria-label="Links">
        <a class="nav-link" href="/">Search</a>
        <a class="nav-link" href="/jobs/">Employers</a>
        <a class="nav-link" href="/roles/">Browse</a>
        <a class="nav-link" href="https://github.com/sanketmuchhala/jobboard" rel="noopener">GitHub</a>
      </nav>
    </header>
    <main id="main" class="seo">
{body}
    </main>
{site_footer()}
  </div>
</body>
</html>
"""


def _footer_link(href: str, label: str) -> str:
    ext = ' rel="noopener"' if href.startswith("https://") else ""
    return f'<li><a href="{href}"{ext}>{label}</a></li>'


def site_footer(popular: str = "", meta: str = "") -> str:
    """The shared footer. popular: <li> links for the home page's "Popular" column; meta: the board's summary line."""
    cols = "".join(
        f'\n        <nav class="footer-col" aria-label="{name}"><p class="footer-heading">{name}</p>'
        f'<ul>{"".join(_footer_link(h, t) for h, t in links)}</ul></nav>'
        for name, links in FOOTER_GROUPS.items())
    if popular:
        cols += ('\n        <nav class="footer-col footer-popular" aria-label="Popular"><p class="footer-heading">'
                 f'Popular</p><ul>{popular}</ul></nav>')
    return f"""    <footer class="site-footer">
      <div class="footer-grid">{cols}
      </div>
      <div class="footer-bottom">
        <p class="footer-message">{FOOTER_MESSAGE}</p>
        <p class="footer-note">{FOOTER_NOTE}</p>{meta}
      </div>
    </footer>"""


def _crumb_nav(items: list[tuple[str, str]]) -> str:
    links = [f'<a href="{p}">{esc(n)}</a>' for n, p in items[:-1]] + [f"<span>{esc(items[-1][0])}</span>"]
    return f'      <nav class="crumbs" aria-label="Breadcrumb">{" / ".join(links)}</nav>'


def _facts(rec: dict) -> list[str]:
    facts = []
    if rec["work_model"]:
        facts.append(WORK_LABELS[rec["work_model"]])
    if rec["seniority"]:
        facts.append(SENIORITY_LABELS.get(rec["seniority"], rec["seniority"]))
    if rec["category"] in CATEGORY_LABELS:
        facts.append(CATEGORY_LABELS[rec["category"]])
    pay = money(rec.get("compensation"))
    if pay:
        facts.append(pay)
    if rec["visa_sponsorship"] is True:
        facts.append("Visa sponsorship mentioned")
    return facts


def job_list(recs: list[dict], show_company: bool = True) -> str:
    rows = []
    for r in recs:
        meta = " · ".join(x for x in ([r["company"]] if show_company else []) + [r["location"] or ""]
                          + _facts(r)[:2] if x)
        key = company_key(r)
        rows.append(f'        <li class="seo-row">{logo_tile(r["company"], logo_path(key))}<div>'
                    f'<a href="{job_path(r)}">{esc(r["title"])}</a><span class="seo-meta">{esc(meta)}</span>'
                    "</div></li>")
    return '      <ul class="seo-list">\n' + "\n".join(rows) + "\n      </ul>"


def _freshest(recs: list[dict]) -> list[dict]:
    return sorted(recs, key=lambda r: (r["liveness"]["first_seen_at"] or "", r["canonical_id"]), reverse=True)


def _fact_rows(rec: dict) -> list[tuple[str, str]]:
    live = rec["liveness"]
    rows = [("Location", rec["location"] or (country_name(rec["country"]).removeprefix("the ")
                                             if rec.get("country") else ""))]
    if rec["work_model"]:
        rows.append(("Work model", WORK_LABELS[rec["work_model"]]))
    if rec["seniority"]:
        rows.append(("Level", SENIORITY_LABELS.get(rec["seniority"], rec["seniority"])))
    if rec["category"] in CATEGORY_LABELS:
        rows.append(("Category", CATEGORY_LABELS[rec["category"]]))
    rows.append(("Pay", money(rec.get("compensation")) or "Not posted"))
    if rec["visa_sponsorship"] is True:
        rows.append(("Visa", "Sponsorship mentioned"))
    elif rec["visa_sponsorship"] is False:
        rows.append(("Visa", "No sponsorship"))
    rows.append(("First seen", _date(live["first_seen_at"])))
    if live.get("last_verified_at"):
        rows.append(("Last verified open", _date(live["last_verified_at"])))
    if live.get("days_open") is not None:
        rows.append(("Days open", f"{live['days_open']} (observed)"))
    if live.get("repost_count_90d"):
        rows.append(("Reposted", f"{live['repost_count_90d']}× in 90 days (observed)"))
    return [(k, v) for k, v in rows if v]


def job_page(rec: dict, row: dict, description_md: str, siblings: list[dict], logo: str = "") -> str:
    path, ckey = job_path(rec), company_key(rec)
    desc_html = md_to_html(description_md)
    where = rec["location"] or (country_name(rec["country"]) if rec.get("country") else "")
    title = f"{rec['title']} at {rec['company']}" + (f" ({where})" if where else "")
    first = _date(rec["liveness"]["first_seen_at"])
    summary = (f"{rec['title']} at {rec['company']}" + (f", {where}" if where else "")
               + f". First seen {first}; apply directly on {rec['company']}'s own job board.")
    crumbs = [("Jobs", "/jobs/"), (f"{rec['company']} jobs", f"/jobs/{ckey}/"), (rec["title"], path)]
    ld = [breadcrumbs(crumbs)]
    posting = job_posting(rec, row, desc_html)
    if posting:
        ld.insert(0, posting)
    company = esc(rec["company"])
    href = esc(rec["apply_url"])
    chips = "".join(f'<li class="chip-tag">{esc(f)}</li>' for f in _facts(rec))
    facts = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in _fact_rows(rec))
    stack = "".join(f'<li class="chip-tag chip-mono">{esc(t)}</li>' for t in rec["stack_tags"])
    links = [f'<a href="/jobs/{ckey}/">All {company} roles</a>']
    if rec["category"] in CATEGORY_LABELS:
        links.append(f'<a href="/roles/{rec["category"]}/">{esc(CATEGORY_LABELS[rec["category"]])} roles</a>')
    if rec["work_model"] == "remote":
        links.append('<a href="/roles/remote/">Remote roles</a>')
    others = [s for s in siblings if s["canonical_id"] != rec["canonical_id"]][:RELATED]
    more = "".join(f'<li><a href="{job_path(o)}">{esc(o["title"])}</a>'
                   f'<span>{esc(o["location"] or "")}</span></li>' for o in others)
    apply_btn = (f'<a class="btn-apply" href="{href}" rel="nofollow noopener" target="_blank">'
                 f'Apply on {company}&rsquo;s site <span aria-hidden="true">&nearr;</span></a>')
    body = f"""      <div class="jp-grid">
      <div class="jp-left">
{_crumb_nav(crumbs)}
      <header class="jp-head">
        <div class="jp-head-text">
          <a class="jp-company" href="/jobs/{ckey}/">{company}</a>
          <h1>{esc(rec['title'])}</h1>
          <p class="jp-where">{esc(where)}</p>
          {f'<ul class="chip-tags">{chips}</ul>' if chips else ''}
        </div>
        <a class="jp-logo" href="/jobs/{ckey}/" title="All {company} roles">{logo_tile(rec["company"], logo, "lg")}</a>
        <div class="jp-head-cta">{apply_btn}</div>
      </header>
        <article class="jp-main seo-description">
          <h2>About the role</h2>
{desc_html or '<p>The employer has not published a description on its job board. See the apply link.</p>'}
          <div class="jp-end">{apply_btn}<p>Applications go to {company}&rsquo;s own job board. We never ask you to
            sign up.</p></div>
        </article>
      </div>
        <aside class="jp-side">
          <section class="jp-card">
            {apply_btn}
            <p class="jp-card-note">Opens {company}&rsquo;s own job board in a new tab.</p>
            <dl class="jp-facts">{facts}</dl>
          </section>
          {f'<section class="jp-card"><h2>Skills mentioned</h2><ul class="chip-tags">{stack}</ul></section>'
           if stack else ''}
          {f'<section class="jp-card"><h2>More at {company}</h2><ul class="jp-more">{more}</ul>'
           f'<a class="jp-all" href="/jobs/{ckey}/">All {company} roles &rarr;</a></section>' if more else ''}
          <nav class="jp-card jp-links" aria-label="Related">{" · ".join(links)}</nav>
        </aside>
      </div>"""
    return page(f"{title} · jobsboard.dev", summary[:300], path, body, ld)


def landing(path: str, h1: str, intro: str, recs: list[dict], crumbs: list[tuple[str, str]],
            show_company: bool = True, extra: str = "", logo: str = "") -> str:
    shown = _freshest(recs)[:LIST_LIMIT]
    more = (f'\n      <p class="seo-more">Showing the {len(shown)} most recently seen of {len(recs):,}. '
            f'<a href="/">Search and filter all of them on the board</a>.</p>' if len(recs) > len(shown) else "")
    heading = f'<div class="lp-head">{logo}<h1>{esc(h1)}</h1></div>' if logo else f"<h1>{esc(h1)}</h1>"
    body = (f"{_crumb_nav(crumbs)}\n      {heading}\n      <p class=\"seo-intro\">{intro}</p>\n"
            f"{job_list(shown, show_company)}{more}{extra}")
    item_list = {"@context": "https://schema.org", "@type": "ItemList", "numberOfItems": len(shown),
                 "itemListElement": [{"@type": "ListItem", "position": i, "url": SITE + job_path(r)}
                                     for i, r in enumerate(shown, 1)]}
    description = re.sub(r"<[^>]+>", "", intro)[:300]
    return page(f"{h1} · jobsboard.dev", description, path, body, [breadcrumbs(crumbs), item_list])


def facets(recs: list[dict]) -> dict[str, tuple[str, str, Callable[[dict], bool]]]:
    """slug -> (heading, phrase used in the intro, predicate)."""
    out: dict[str, tuple[str, str, Callable[[dict], bool]]] = {}
    for cat, label in CATEGORY_LABELS.items():
        out[cat] = (f"{label} jobs", f"{label.lower()} roles", lambda r, c=cat: r["category"] == c)
        out[f"{cat}/remote"] = (f"Remote {label} jobs", f"remote {label.lower()} roles",
                                lambda r, c=cat: r["category"] == c and r["work_model"] == "remote")
    out["remote"] = ("Remote tech jobs", "remote technology roles", lambda r: r["work_model"] == "remote")
    out["hybrid"] = ("Hybrid tech jobs", "hybrid technology roles", lambda r: r["work_model"] == "hybrid")
    out["visa-sponsorship"] = ("Tech jobs that mention visa sponsorship",
                               "technology roles whose posting mentions visa sponsorship",
                               lambda r: r["visa_sponsorship"] is True)
    out["internships"] = ("Tech internships", "technology internships", lambda r: r["seniority"] == "intern")
    out["new-grad"] = ("New grad and entry-level tech jobs", "new grad and junior technology roles",
                       lambda r: r["seniority"] in ("new_grad", "junior"))
    out["senior"] = ("Senior, staff and principal engineering jobs", "senior, staff and principal roles",
                     lambda r: r["seniority"] in ("senior", "staff", "principal"))
    out["with-salary"] = ("Tech jobs with posted pay", "technology roles that publish a pay range",
                          lambda r: bool(r.get("compensation")))
    countries = Counter(r["country"] for r in recs if r.get("country"))
    for code, n in countries.items():
        if n >= MIN_COUNTRY and re.fullmatch(r"[A-Z]{2}", code):
            name = country_name(code)
            short = name.removeprefix("the ")
            out[f"in/{code.lower()}"] = (f"Tech jobs in {short}", f"technology roles in {name}",
                                         lambda r, c=code: r.get("country") == c)
    return out


NOT_FOUND = """      <h1>This page is not here</h1>
      <p class="seo-intro">If you followed a link to a role, it has most likely closed: a role's page is removed
        once the employer's job board stops listing it.</p>
      <p><a class="btn" href="/">Search open roles</a> <a class="btn btn-quiet" href="/roles/">Browse by
        category</a></p>"""


def build(out: Path, recs: list[dict], rows: dict[str, dict], descriptions: dict[str, str]) -> dict:
    """Write every page. rows and descriptions are keyed by canonical_id.

    Returns {"paths": site paths for the sitemap, "browse": [(path, heading)] of the landing pages written}."""
    paths: list[str] = []

    def write(path: str, text: str) -> None:
        target = out / path.lstrip("/") / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        paths.append(path)

    by_company: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_company[company_key(r)].append(r)
    for ckey in by_company:
        by_company[ckey] = _freshest(by_company[ckey])

    logos = {k: logo_path(k) for k in by_company}
    for r in recs:
        write(job_path(r), job_page(r, rows.get(r["canonical_id"], {}), descriptions.get(r["canonical_id"], ""),
                                    by_company[company_key(r)], logos[company_key(r)]))

    names = {k: Counter(r["company"] for r in v).most_common(1)[0][0] for k, v in by_company.items()}
    for ckey, items in by_company.items():
        name = names[ckey]
        remote = sum(1 for r in items if r["work_model"] == "remote")
        intro = (f"{len(items):,} open technology role{'s' if len(items) != 1 else ''} at {esc(name)}, read from "
                 f"{esc(name)}'s own public job board" + (f", {remote:,} of them remote" if remote else "")
                 + ". Every apply link goes straight to the employer.")
        write(f"/jobs/{ckey}/", landing(f"/jobs/{ckey}/", f"{name} jobs", intro, items,
                                        [("Jobs", "/jobs/"), (f"{name} jobs", f"/jobs/{ckey}/")],
                                        show_company=False, logo=logo_tile(name, logos[ckey], "lg")))

    order = sorted(by_company, key=lambda k: names[k].lower())
    rows_html = "\n".join(f'        <li class="seo-row">{logo_tile(names[k], logos[k])}<div><a href="/jobs/{k}/">'
                          f'{esc(names[k])} jobs</a><span class="seo-meta">{len(by_company[k]):,} open</span>'
                          "</div></li>" for k in order)
    write("/jobs/", page(
        "Tech jobs by employer · jobsboard.dev",
        f"Open technology roles at {len(order):,} employers, read from their own public job boards.",
        "/jobs/",
        f'{_crumb_nav([("Jobs", "/jobs/")])}\n      <h1>Tech jobs by employer</h1>\n'
        f'      <p class="seo-intro">{len(recs):,} open technology roles at {len(order):,} employers, read from '
        f"each employer's own public job board and refreshed hourly.</p>\n"
        f'      <ul class="seo-list seo-cols">\n{rows_html}\n      </ul>',
        [breadcrumbs([("Jobs", "/jobs/")])]))

    written: list[tuple[str, str, int]] = []
    for slug, (h1, phrase, keep) in facets(recs).items():
        items = [r for r in recs if keep(r)]
        if len(items) < MIN_FACET:
            continue
        companies = len({company_key(r) for r in items})
        intro = (f"{len(items):,} open {esc(phrase)} at {companies:,} employer{'s' if companies != 1 else ''}, read "
                 "from employers' own public job boards and refreshed hourly. Apply links go straight to the "
                 "employer.")
        path = f"/roles/{slug}/"
        write(path, landing(path, h1, intro, items, [("Browse", "/roles/"), (h1, path)]))
        written.append((slug, h1, len(items)))

    groups = {"By category": [w for w in written if "/" not in w[0] and w[0] in CATEGORY_LABELS],
              "Remote by category": [w for w in written if w[0].endswith("/remote")],
              "By work model, level and pay": [w for w in written if "/" not in w[0] and w[0] not in CATEGORY_LABELS],
              "By country": [w for w in written if w[0].startswith("in/")]}
    sections = "".join(
        f"\n      <h2>{esc(g)}</h2>\n      <ul class=\"seo-list seo-cols\">\n"
        + "\n".join(f'        <li><a href="/roles/{s}/">{esc(h)}</a><span class="seo-meta">{n:,} open</span></li>'
                    for s, h, n in sorted(items, key=lambda w: -w[2]))
        + "\n      </ul>" for g, items in groups.items() if items)
    write("/roles/", page(
        "Browse tech jobs by category, location and level · jobsboard.dev",
        "Open technology roles grouped by category, remote or hybrid, visa sponsorship, level and country.",
        "/roles/",
        f'{_crumb_nav([("Browse", "/roles/")])}\n      <h1>Browse tech jobs</h1>\n'
        f'      <p class="seo-intro">{len(recs):,} open technology roles from employers\' own public job boards. '
        f'Pick a group, or <a href="/jobs/">browse by employer</a>.</p>{sections}',
        [breadcrumbs([("Browse", "/roles/")])]))

    (out / "404.html").write_text(page("Page not found · jobsboard.dev", "This page is not on jobsboard.dev.",
                                       "/404.html", NOT_FOUND, robots="noindex"))
    browse = [("/roles/", "Browse all"), ("/jobs/", "By employer")] + [
        (f"/roles/{s}/", h) for s, h, _ in sorted(written, key=lambda w: -w[2]) if "/" not in s]
    return {"paths": paths, "browse": browse}


def browse_links(browse: list[tuple[str, str]], limit: int = POPULAR_LIMIT) -> str:
    """The home page footer's "Popular" column: the largest landing pages, so crawlers reach them without
    JavaScript. Pages the fixed "Jobs" column already links are skipped."""
    fixed = {h for links in FOOTER_GROUPS.values() for h, _ in links}
    return "".join(_footer_link(p, esc(label)) for p, label in [b for b in browse if b[0] not in fixed][:limit])
