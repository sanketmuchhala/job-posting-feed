"""Grow data/companies.csv from open-source lists of company ATS boards, adding only boards that answer live.

    uv run python scripts/bootstrap_companies.py --dry-run           # list candidates, no probing
    uv run python scripts/bootstrap_companies.py --target 800        # probe and add until 800 rows
    uv run python scripts/bootstrap_companies.py --retier            # recompute tiers only (no network)

Sources (fetched fresh each run; their slugs are hints, never trusted):
  GabeTHEGeek/tolara-atlas        data/companies.csv     curated tech and VC-backed employers
  Kayvan-Zahiri/state-of-ats-2026 data/companies.csv     major employers with their ATS (MIT)
  FranRom/pupila                  config/slugs.json      curated tech slugs (MIT)
  jain777/jobclaw-skills          knowledge/companies/companies.csv (MIT)

A candidate is added only when ingest.verify_companies.verify returns "verified": HTTP 200 from the
documented endpoint, at least one job, at least one apply URL through the URL gate, at least one
CS-classified job, and (Greenhouse) the board's own name matches. Nothing is removed. Existing rows keep
their values. Tiers: the TIER_A_SIZE boards with the most CS jobs are tier A, the rest tier B
(counts from the probe, or from --counts for boards already on the roster).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from ingest import roster  # noqa: E402
from ingest.sources import SOURCES  # noqa: E402

RAW = "https://raw.githubusercontent.com"
LISTS = {
    "tolara-atlas": f"{RAW}/GabeTHEGeek/tolara-atlas/HEAD/data/companies.csv",
    "state-of-ats-2026": f"{RAW}/Kayvan-Zahiri/state-of-ats-2026/HEAD/data/companies.csv",
    "pupila": f"{RAW}/FranRom/pupila/HEAD/config/slugs.json",
    "jobclaw": f"{RAW}/jain777/jobclaw-skills/HEAD/knowledge/companies/companies.csv",
}
TIER_A_SIZE = 160
COUNTS = roster.ROOT / "reports" / "roster_counts.json"


@dataclass
class Candidate:
    provider: str
    token: str
    name: str
    industry: str
    source: str


def _csv(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def parse(source: str, text: str) -> list[Candidate]:
    out: list[Candidate] = []
    if source == "tolara-atlas":
        for r in _csv(text):
            if r.get("status") == "verified":
                out.append(Candidate(r["platform"].lower(), r["token"], r["company"], "", source))
    elif source == "state-of-ats-2026":
        for r in _csv(text):
            out.append(Candidate(r["ats_system"].lower(), r["slug"], r["name"], r.get("industry", ""), source))
    elif source == "pupila":
        data = json.loads(text)
        for provider in ("greenhouse", "ashby", "lever", "recruitee"):
            for e in data.get(provider) or []:
                token = e if isinstance(e, str) else (e.get("slug") or e.get("token") or "")
                name = token if isinstance(e, str) else (e.get("name") or token)
                if token:
                    out.append(Candidate(provider, str(token), str(name), "", source))
    elif source == "jobclaw":
        for r in _csv(text):
            if r.get("ats") and r.get("token"):
                industry = " ".join(x for x in (r.get("sector", ""), r.get("tracks", "")) if x)
                out.append(Candidate(r["ats"].lower(), r["token"], r["name"], industry, source))
    return out


def candidates(client: httpx.Client, have: set[tuple[str, str]]) -> list[Candidate]:
    """Fetchable candidates not on the roster, deduplicated by (provider, token), first source wins."""
    enabled = {name for name, s in SOURCES.items() if s.enabled and name != "workday"}  # Workday tokens need site
    seen = set(have)
    out: list[Candidate] = []
    for source, url in LISTS.items():
        resp = client.get(url)
        if resp.status_code != 200:
            print(f"skip {source}: HTTP {resp.status_code}")
            continue
        for c in parse(source, resp.text):
            key = (c.provider, c.token.lower())
            if c.provider in enabled and roster.TOKEN[c.provider].match(c.token) and key not in seen:
                seen.add(key)
                out.append(c)
    return out


def retier(rows: list[roster.Row], counts: dict[str, int]) -> None:
    ranked = sorted(rows, key=lambda r: (-counts.get(f"{r.ats_provider}:{r.board_token.lower()}", 0), r.company_slug))
    top = {r.company_slug for r in ranked[:TIER_A_SIZE]}
    for r in rows:
        r.tier = "A" if r.company_slug in top else "B"


def db_counts(path: Path, rows: list[roster.Row]) -> dict[str, int]:
    """Open, CS-classified jobs per roster board, read from a pipeline database."""
    import sqlite3

    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        got = dict(((ats, slug.lower()), n) for ats, slug, n in con.execute(
            "SELECT ats, company_slug, COUNT(*) FROM jobs WHERE status = 'active' "
            "AND classification_status = 'classified' GROUP BY ats, company_slug"))
    finally:
        con.close()
    out = {}
    for r in rows:
        c = roster.to_company(r)
        out[f"{r.ats_provider}:{r.board_token.lower()}"] = got.get((c.ats, c.slug.lower()), 0)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", type=Path, default=roster.DEFAULT_CSV)
    ap.add_argument("--target", type=int, default=800, help="stop adding at this many rows")
    ap.add_argument("--max-probes", type=int, default=2000)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--retier", action="store_true", help="only recompute tiers from reports/roster_counts.json")
    ap.add_argument("--db", type=Path, help="SQLite database whose open CS jobs per board seed the tier counts")
    args = ap.parse_args(argv)

    rows = roster.read(args.csv)
    counts: dict[str, int] = json.loads(COUNTS.read_text()) if COUNTS.exists() else {}
    if args.db:
        counts.update(db_counts(args.db, rows))
    if args.retier:
        retier(rows, counts)
        roster.write(rows, args.csv)
        print(f"retiered {len(rows)} rows: {sum(r.tier == 'A' for r in rows)} tier A")
        return 0

    have = {(r.ats_provider, r.board_token.lower()) for r in rows}
    with httpx.Client(timeout=30, follow_redirects=True) as gh:
        todo = candidates(gh, have)
    print(f"{len(rows)} rows on the roster; {len(todo)} new candidates")
    if args.dry_run:
        for c in todo[:50]:
            print(f"  {c.provider}/{c.token} ({c.name}) from {c.source}")
        return 0

    from datetime import UTC, datetime

    from ingest.base import Company
    from ingest.http import PoliteClient
    from ingest.verify_companies import verify

    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    taken = {r.company_slug for r in rows}
    client = PoliteClient()
    added = probed = 0
    try:
        for c in todo:
            if len(rows) >= args.target or probed >= args.max_probes:
                break
            probed += 1
            r = verify(client, Company(c.provider, c.token, c.name, c.industry), "candidate", now)
            counts[f"{c.provider}:{c.token.lower()}"] = r.cs_jobs
            print(f"{r.status:12} {c.provider}/{c.token}: jobs={r.jobs} cs={r.cs_jobs} {'; '.join(r.reasons)}")
            if r.status != "verified":
                continue
            row = roster.to_row(Company(c.provider, c.token, r.board_name or c.name, tier="B",
                                        sector=roster.sector_for(c.industry or c.name)),
                                notes=f"bootstrap {now[:10]} from {c.source}; {r.cs_jobs} CS of {r.jobs} jobs")
            base, n = row.company_slug, 2
            while row.company_slug in taken:
                row.company_slug, n = f"{base}-{n}", n + 1
            taken.add(row.company_slug)
            rows.append(row)
            added += 1
    finally:
        client.close()
    retier(rows, counts)
    errors = roster.validate(rows)
    if errors:
        print("refusing to write an invalid roster:\n  " + "\n  ".join(errors[:20]))
        return 1
    roster.write(rows, args.csv)
    COUNTS.parent.mkdir(exist_ok=True)
    COUNTS.write_text(json.dumps(dict(sorted(counts.items())), indent=0) + "\n")
    print(f"probed {probed}, added {added}; roster now {len(rows)} rows ({sum(r.tier == 'A' for r in rows)} tier A)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
