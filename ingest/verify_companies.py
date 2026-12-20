"""Verify company boards live before they go into config/companies.yml.

    uv run python -m ingest.verify_companies                         # candidates + current companies
    uv run python -m ingest.verify_companies --only candidates       # or: --only current
    uv run python -m ingest.verify_companies --apply-additions       # add verified candidates to companies.yml
    uv run python -m ingest.verify_companies --apply-from-report reports/company_verification.json  # no network

Read-only GETs to the documented public APIs through PoliteClient (robots.txt, 2 req/s per host, backoff).
Checks per board:
  endpoint   the enabled ATS's documented endpoint answers 200 with the expected JSON shape
  jobs       at least one listed job
  parse      the existing adapter + normalize() accept at least one job
  direct     at least one apply URL passes the URL gate for this slug
  cs         at least one job the classifier labels CS
  identity   Greenhouse: the board's own name matches the configured name. Lever and Ashby have no
             name endpoint, so the slug must plausibly match the name, and the result is marked weaker.
Outcomes: verified | needs_review (works, but identity is unconfirmed or there are no CS jobs) |
invalid (404, empty, nothing parses, no direct URL, identity mismatch) | transient (429, 5xx, timeout).
Transient boards are never proposed for removal.

Writes reports/company_verification.json and .md. Removals from companies.yml are only proposed.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml

from ingest.base import BoardNotFound, Company
from ingest.classify import CLASSIFIED, classify
from ingest.config import DEFAULT_PATH, load_companies
from ingest.http import PoliteClient, RobotsDisallowed
from ingest.normalize import RecordRejected, norm_company, normalize
from ingest.sources import SOURCES
from ingest.url_validator import is_direct

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = ROOT / "config" / "company_candidates.yml"
REPORTS = ROOT / "reports"
GREENHOUSE_BOARD = "https://boards-api.greenhouse.io/v1/boards/{slug}"
ENDPOINT_DOCS = {
    "greenhouse": "https://developers.greenhouse.io/job-board.html",
    "lever": "https://github.com/lever/postings-api",
    "ashby": "https://developers.ashbyhq.com/docs/public-job-posting-api",
    "workday": "career-site JSON endpoint (no public docs; owner-approved 2026-12-20)",
    "recruitee": "https://docs.recruitee.com/reference/offers",
    "pinpoint": "https://developers.pinpointhq.com/docs/job-board-api",
    "hn_whoishiring": "https://hn.algolia.com/api",
}


@dataclass
class Result:
    ats: str
    slug: str
    name: str
    industry: str
    origin: str  # current | candidate
    status: str = "invalid"
    endpoint: str = ""
    http: str = ""
    jobs: int = 0
    parsed: int = 0
    direct: int = 0
    cs_jobs: int = 0
    identity: str = "unchecked"
    board_name: str = ""
    sample: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    checked_at: str = ""
    board: str = ""  # Workday: "{wdN}/{site}"


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def slug_plausible(slug: str, name: str) -> bool:
    s, n = _compact(slug), _compact(norm_company(name) or name)
    first = _compact((norm_company(name) or name).split()[0]) if name.strip() else ""
    return bool(s) and (s == n or s.startswith(n) or n.startswith(s) or (len(first) >= 3 and first in s))


def _identity(client: PoliteClient, company: Company, r: Result) -> None:
    if company.ats != "greenhouse":
        r.identity = "slug_plausible" if slug_plausible(company.slug, company.name) else "unconfirmed"
        return
    resp = client.get(GREENHOUSE_BOARD.format(slug=company.slug))
    if resp.status_code != 200:
        r.identity = "unconfirmed"
        return
    board = resp.json().get("name", "") if isinstance(resp.json(), dict) else ""
    r.board_name = str(board)[:200]
    a, b = _compact(norm_company(board) or board), _compact(norm_company(company.name) or company.name)
    r.identity = "confirmed" if a and b and (a == b or a.startswith(b) or b.startswith(a)) else "mismatch"


def verify(client: PoliteClient, company: Company, origin: str, now: str) -> Result:
    r = Result(company.ats, company.slug, company.name, company.industry, origin, checked_at=now, board=company.board,
               endpoint=ENDPOINT_DOCS.get(company.ats, ""))
    src = SOURCES.get(company.ats)
    if not src or not src.enabled:
        r.http, r.status = "disabled_source", "invalid"
        r.reasons.append(f"source {company.ats} is not enabled")
        return r
    try:
        raw = (src.worker.fetch(client, company, detail_cap=3) if company.ats == "workday"
               else src.worker.fetch(client, company))
        r.http = "ok"
    except BoardNotFound as e:
        r.http, r.status = "not_found", "invalid"
        r.reasons.append(str(e))
        return r
    except RobotsDisallowed as e:
        r.http, r.status = "robots_disallowed", "invalid"
        r.reasons.append(str(e))
        return r
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        r.http = str(code)
        r.status = "transient" if code == 429 or code >= 500 else "invalid"
        r.reasons.append(f"HTTP {code}")
        return r
    except (httpx.TransportError, httpx.TimeoutException) as e:
        r.http, r.status = "network", "transient"
        r.reasons.append(type(e).__name__)
        return r
    except (ValueError, KeyError, TypeError) as e:
        r.http, r.status = "bad_shape", "invalid"
        r.reasons.append(f"unexpected response shape: {type(e).__name__}")
        return r

    r.jobs = len(raw)
    for rec in raw:
        try:
            job = normalize(rec, ats=company.ats, company_slug=company.slug, fetched_at=now)
        except RecordRejected:
            continue
        r.parsed += 1
        if is_direct(job.apply_url, company.slug):
            r.direct += 1
            if classify(job.title).classification_status == CLASSIFIED:
                r.cs_jobs += 1
                if not r.sample:
                    r.sample = {"title": job.title, "apply_url": job.apply_url}
    try:
        _identity(client, company, r)
    except (httpx.HTTPError, RobotsDisallowed, ValueError):
        r.identity = "unconfirmed"

    if r.jobs == 0:
        r.reasons.append("no listed jobs")
    if r.jobs and r.parsed == 0:
        r.reasons.append("adapter parsed no jobs")
    if r.parsed and r.direct == 0:
        r.reasons.append("no apply URL passed the URL gate")
    if r.identity == "mismatch":
        r.reasons.append(f"board name {r.board_name!r} does not match {company.name!r}")
    if r.reasons:
        r.status = "invalid"
        return r
    if r.cs_jobs == 0:
        r.reasons.append("no CS-classified jobs")
    if r.identity == "unconfirmed":
        r.reasons.append("identity unconfirmed (slug does not resemble the name)")
    r.status = "needs_review" if r.reasons else "verified"
    return r


def _load(path: Path) -> list[Company]:
    return load_companies(path) if path.exists() else []


def write_reports(results: list[Result], out: Path, now: str) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    data = {"checked_at": now, "counts": counts, "results": [asdict(r) for r in results]}
    jp = out / "company_verification.json"
    jp.write_text(json.dumps(data, indent=2) + "\n")
    lines = [f"# Company verification ({now})", "",
             "Generated by `python -m ingest.verify_companies`. Live, read-only checks of each board's public API.",
             "", "Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
             "| ATS | Slug | Name | Origin | Status | Jobs | Direct | CS | Identity | Notes |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda x: (x.status != "verified", x.ats, x.slug)):
        ident = r.identity + (f" ({r.board_name})" if r.board_name else "")
        lines.append(f"| {r.ats} | {r.slug} | {r.name} | {r.origin} | {r.status} | {r.jobs} | {r.direct} | "
                     f"{r.cs_jobs} | {ident} | {'; '.join(r.reasons)} |")
    mp = out / "company_verification.md"
    mp.write_text("\n".join(lines) + "\n")
    return jp, mp


def add_verified(results: list[Result], path: Path = DEFAULT_PATH) -> list[Result]:
    """Append verified candidates to the roster (YAML: text append keeps comments; CSV: new rows). Never removes."""
    current = {(c.ats, c.slug.lower()) for c in _load(path)}
    adds = [r for r in results if r.origin == "candidate" and r.status == "verified"
            and (r.ats, r.slug.lower()) not in current]
    if not adds:
        return []
    if path.suffix == ".csv":
        from ingest import roster

        rows = roster.read(path)
        taken = {r.company_slug for r in rows}
        for r in adds:
            row = roster.to_row(Company(r.ats, r.slug, r.name, board=r.board, tier="B",
                                        sector=roster.sector_for(r.industry)),
                                notes=f"verified {r.checked_at[:10]}; {r.cs_jobs} CS jobs")
            base, n = row.company_slug, 2
            while row.company_slug in taken:
                row.company_slug, n = f"{base}-{n}", n + 1
            taken.add(row.company_slug)
            rows.append(row)
        roster.write(rows, path)
        return adds
    text = path.read_text()
    for ats in ("greenhouse", "lever", "ashby", "workday"):
        group = [r for r in adds if r.ats == ats]
        if not group:
            continue
        entries = "".join(
            f"  - {{slug: {r.slug}, " + (f"board: {r.board}, " if r.board else "")
            + f"name: {json.dumps(r.name)}, industry: {json.dumps(r.industry)}}}\n" for r in group)
        m = re.search(rf"^{ats}:\n((?:  - .*\n|  #.*\n)*)", text, re.M)
        if m:
            text = text[: m.end()] + entries + text[m.end():]
        else:
            text = text.rstrip("\n") + f"\n\n{ats}:\n{entries}"
    yaml.safe_load(text)  # still valid YAML
    path.write_text(text)
    return adds


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify company boards live.")
    ap.add_argument("--only", choices=["current", "candidates"], default=None)
    ap.add_argument("--companies", type=Path, default=DEFAULT_PATH)
    ap.add_argument("--candidates", type=Path, default=CANDIDATES)
    ap.add_argument("--out", type=Path, default=REPORTS)
    ap.add_argument("--apply-additions", action="store_true", help="append verified candidates to companies.yml")
    ap.add_argument("--apply-from-report", type=Path, default=None,
                    help="append the verified candidates of an existing report (no network)")
    args = ap.parse_args(argv)
    if args.apply_from_report:
        data = json.loads(args.apply_from_report.read_text())
        results = [Result(**r) for r in data["results"]]
        added = add_verified(results, args.companies)
        print(f"added {len(added)} verified candidate(s) from {args.apply_from_report} (checked {data['checked_at']})")
        return 0
    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    todo: list[tuple[Company, str]] = []
    current = _load(args.companies)
    if args.only != "candidates":
        todo += [(c, "current") for c in current]
    if args.only != "current":
        have = {(c.ats, c.slug.lower()) for c in current}
        todo += [(c, "candidate") for c in _load(args.candidates) if (c.ats, c.slug.lower()) not in have]
    client = PoliteClient()
    results = []
    try:
        for company, origin in todo:
            r = verify(client, company, origin, now)
            results.append(r)
            print(f"{r.status:12} {r.ats}/{r.slug}: jobs={r.jobs} direct={r.direct} cs={r.cs_jobs} "
                  f"identity={r.identity} {'; '.join(r.reasons)}")
    finally:
        client.close()
    jp, mp = write_reports(results, args.out, now)
    print(f"wrote {jp} and {mp} ({client.requests} requests)")
    drop = [r for r in results if r.origin == "current" and r.status == "invalid"]
    if drop:
        print("PROPOSED removals from companies.yml (not applied; needs approval):")
        for r in drop:
            print(f"  - {r.ats}/{r.slug}: {'; '.join(r.reasons)}")
    if args.apply_additions:
        added = add_verified(results, args.companies)
        print(f"added {len(added)} verified candidate(s) to {args.companies}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
