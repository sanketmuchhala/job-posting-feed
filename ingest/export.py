"""`make export`: write the public feed for the board, active jobs only.

Writes OUT/data/jobs.json (compact: a column list plus one array per job, read by the board's static
fallback) and OUT/data/jobs.csv. Expired, closed and quarantined records never appear.

Compatibility: schema stays "jobboard/direct-v1". The original 11 columns keep their names and positions;
the CS columns (category ... company_slug) are appended after them, and a "taxonomy" lookup is added.
Read columns by name from "columns". CSV columns are likewise only appended.

Usage: python -m ingest.export [--database-url URL] [--out public]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from db import store
from ingest.roles import FRONTLINE, LABELS, ROLES, classify_role
from ingest.taxonomy import load as load_taxonomy
from ingest.url_validator import is_direct, owner_slug

log = logging.getLogger("export")

WEB = Path(__file__).resolve().parent.parent / "web"
# The first 11 columns are the original contract and never move; new columns are only ever appended.
LEGACY_COLUMNS = ["id", "title", "company", "location", "work_model", "posted", "url", "tracks", "first_seen", "role",
                  "ats"]
CS_COLUMNS = ["category", "subcategory", "seniority", "work_mode", "countries", "remote_scope", "salary_min",
              "salary_max", "salary_currency", "salary_period", "visa", "classification", "company_slug", "cities",
              "reposts", "page"]  # reposts: repost_count_90d (ingest/lineage.py); page: /jobs/... or ""
COLUMNS = LEGACY_COLUMNS + CS_COLUMNS
ROLE_INDEX = {rid: i for i, (rid, _) in enumerate(ROLES)}
CSV_COLUMNS = [
    "title",
    "company",
    "location",
    "role",
    "job_type",
    "work_model",
    "posted_date",
    "apply_url",
    "ats",
    "first_seen_at",
    "category",
    "subcategory",
    "seniority",
    "work_mode",
    "countries",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "visa_sponsorship",
]
INTERN = re.compile(r"\b(?:intern|interns|internship|co-?op|summer analyst|summer associate|apprentice\w*)\b", re.I)
NEW_GRAD = re.compile(
    r"\b(?:new grad\w*|graduate|university|campus|entry[- ]level|early career|college|"
    r"recent grad\w*|junior|associate engineer|engineer i|analyst i|level 1|residency)\b",
    re.I,
)
TRACK_BITS = {"internship": 1, "new grad": 2, "experienced": 4}


def tracks(title: str) -> int:
    if INTERN.search(title):
        return 1
    if NEW_GRAD.search(title):
        return 2
    return 4


def board_data(db: store.DB, now: datetime) -> dict:
    rows = db.query(
        "SELECT id, title, company, location, work_model, posted_at, apply_url, company_slug, first_seen_at, "
        "ats, category, subcategory, seniority, work_mode, remote_scope, salary_min, salary_max, salary_currency, "
        "salary_period, visa_sponsorship, classification_status, repost_count_90d "
        "FROM jobs WHERE status = 'active' ORDER BY COALESCE(posted_at, first_seen_at) DESC, id"
    )
    countries: dict[str, list[str]] = {}
    cities: dict[str, list[str]] = {}
    for jid, country, city in db.query(
        "SELECT l.job_id, l.country, l.city FROM job_locations l JOIN jobs j ON j.id = l.job_id "
        "WHERE j.status = 'active' ORDER BY l.job_id, l.position"
    ):
        if country and country not in countries.setdefault(jid, []):
            countries[jid].append(country)
        if city and city not in cities.setdefault(jid, []):
            cities[jid].append(city)
    jobs = []
    for (jid, title, company, location, work, posted, url, slug, first, ats, cat, sub, level, mode, scope, smin,
         smax, cur, period, visa, cstatus, reposts) in rows:
        if not is_direct(url, owner_slug(ats, slug)):  # belt and braces: the gate already ran at ingest
            continue
        jobs.append(
            [
                jid,
                title,
                company,
                location,
                work,
                (posted or "")[:10],
                url,
                tracks(title),
                first,
                ROLE_INDEX[classify_role(title)],
                ats,
                cat,
                sub,
                level or "unknown",
                mode or "unknown",
                countries.get(jid, []),
                scope,
                smin,
                smax,
                cur,
                period,
                visa or "unknown",
                cstatus or "pending",
                slug,
                cities.get(jid, []),
                reposts or 0,
                "",  # page: filled by export() once the job pages are written
            ]
        )
    tax = load_taxonomy()
    return {
        "schema": "jobboard/direct-v1",
        "generated_at": now.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "columns": COLUMNS,
        "roles": [list(r) for r in ROLES],
        "hidden_by_default": [FRONTLINE],
        "taxonomy": {
            "version": tax.version,
            "categories": [[c.slug, c.label] for c in tax.categories.values()],
            "subcategories": [[s.slug, s.label, s.category] for s in tax.subcategories.values()],
        },
        "jobs": jobs,
        "counts": {"open": len(jobs), "companies": len({(r[2]) for r in jobs})},
    }


def board_csv(data: dict) -> str:
    at = {c: i for i, c in enumerate(data["columns"])}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for r in data["jobs"]:
        kinds = "; ".join(k for k, bit in TRACK_BITS.items() if r[at["tracks"]] & bit)
        w.writerow(
            [
                r[at["title"]],
                r[at["company"]],
                r[at["location"]],
                LABELS[ROLES[r[at["role"]]][0]],
                kinds,
                r[at["work_model"]],
                r[at["posted"]],
                r[at["url"]],
                r[at["ats"]],
                r[at["first_seen"]],
                r[at["category"]] or "",
                r[at["subcategory"]] or "",
                r[at["seniority"]],
                r[at["work_mode"]],
                " ".join(r[at["countries"]]),
                "" if r[at["salary_min"]] is None else r[at["salary_min"]],
                "" if r[at["salary_max"]] is None else r[at["salary_max"]],
                r[at["salary_currency"]] or "",
                r[at["salary_period"]] or "",
                r[at["visa"]],
            ]
        )
    return buf.getvalue()


TOKENS = Path(__file__).resolve().parent.parent / "config" / "webmcp_tokens.json"
OT_MARKER = "<!-- origin-trial -->"


def origin_trial_tags(index: Path, tokens_file: Path = TOKENS) -> int:
    """Replace the marker in index.html with one origin-trial meta tag per configured token (none: removed)."""
    if not index.is_file():
        return 0
    tokens = []
    if tokens_file.is_file():
        listed = json.loads(tokens_file.read_text()).get("tokens", [])
        tokens = [t for t in listed if isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9+/=]+", t)]
    tags = "\n  ".join(f'<meta http-equiv="origin-trial" content="{t}">' for t in tokens)
    html = index.read_text()
    if not tags:
        html = html.replace(f"  {OT_MARKER}\n", "")
    index.write_text(html.replace(OT_MARKER, tags))
    return len(tokens)


def export(db: store.DB, out: Path, now: datetime | None = None, with_site: bool = True) -> int:
    data = board_data(db, now or datetime.now(UTC))
    if with_site:
        shutil.copytree(WEB, out, dirs_exist_ok=True, ignore=shutil.ignore_patterns("tests"))  # site files only
        (out / ".nojekyll").write_text("")
        origin_trial_tags(out / "index.html")
    if with_site:
        from ingest import artifacts
        pages: dict[int, str] = {}
        summary = artifacts.build(db, out, now or datetime.now(UTC), job_pages=pages)
        log.info("artifacts: %s", summary)
        at = COLUMNS.index("page")
        for row in data["jobs"]:  # the board links each title to the role's own page when it has one
            row[at] = pages.get(row[0], "")
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / "data" / "jobs.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    from ingest import board_split
    (out / "data" / "board").mkdir(parents=True, exist_ok=True)
    for name, doc in board_split.split(data).items():  # what the homepage loads (data/jobs.json stays public)
        (out / "data" / "board" / f"{name}.json").write_text(
            json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    (out / "data" / "jobs.csv").write_text(board_csv(data))
    return len(data["jobs"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="export")
    ap.add_argument("--database-url")
    ap.add_argument("--out", type=Path, default=Path("public"))
    ap.add_argument("--data-only", action="store_true", help="write data/ only, without copying web/")
    args = ap.parse_args(argv)
    # Read-only: never migrates, so it can run as the SELECT-only api_reader role.
    db = store.DB(args.database_url or os.environ.get("DATABASE_URL") or store.DEFAULT_URL)
    pending = store.pending_migrations(db)
    if pending:
        db.close()
        print(f"database not migrated (pending: {', '.join(pending)}); run python -m db.migrate", file=sys.stderr)
        return 1
    n = export(db, args.out, with_site=not args.data_only)
    db.close()
    print(f"exported {n} active jobs to {args.out}/data/jobs.json and jobs.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
