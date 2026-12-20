"""`make export`: write the public feed for the board, active jobs only.

Writes OUT/data/jobs.json (compact: a column list plus one array per job, the format web/assets/board.js
reads) and OUT/data/jobs.csv. Expired, closed and quarantined records never appear.

Usage: python -m ingest.export [--database-url URL] [--out public]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from db import store
from ingest.roles import FRONTLINE, LABELS, ROLES, classify_role
from ingest.url_validator import is_direct

WEB = Path(__file__).resolve().parent.parent / "web"
COLUMNS = ["id", "title", "company", "location", "work_model", "posted", "url", "tracks", "first_seen", "role", "ats"]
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
        "ats FROM jobs WHERE status = 'active' ORDER BY COALESCE(posted_at, first_seen_at) DESC, id"
    )
    jobs = []
    for jid, title, company, location, work, posted, url, slug, first, ats in rows:
        if not is_direct(url, slug):  # belt and braces: the gate already ran at ingest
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
            ]
        )
    return {
        "schema": "jobboard/direct-v1",
        "generated_at": now.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "columns": COLUMNS,
        "roles": [list(r) for r in ROLES],
        "hidden_by_default": [FRONTLINE],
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
            ]
        )
    return buf.getvalue()


def export(db: store.DB, out: Path, now: datetime | None = None, with_site: bool = True) -> int:
    data = board_data(db, now or datetime.now(UTC))
    if with_site:
        shutil.copytree(WEB, out, dirs_exist_ok=True)
        (out / ".nojekyll").write_text("")
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / "data" / "jobs.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    (out / "data" / "jobs.csv").write_text(board_csv(data))
    return len(data["jobs"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="export")
    ap.add_argument("--database-url")
    ap.add_argument("--out", type=Path, default=Path("public"))
    ap.add_argument("--data-only", action="store_true", help="write data/ only, without copying web/")
    args = ap.parse_args(argv)
    db = store.connect(args.database_url)
    n = export(db, args.out, with_site=not args.data_only)
    db.close()
    print(f"exported {n} active jobs to {args.out}/data/jobs.json and jobs.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
