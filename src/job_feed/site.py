"""The public job board: static pages plus one compact file of every open listing.

Built from a v1 bundle, so the board shows exactly what was validated and published.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from job_feed.models import Listing, Manifest
from job_feed.publisher import MANIFEST_FILE, canonical_json
from job_feed.roles import FRONTLINE, LABELS, ROLES, classify_role

WEB = Path(__file__).parent / "web"
TRACK_BITS = {"internship": 1, "new_grad": 2, "experienced": 4}
SPONSOR_CODE = {"unknown": 0, "historical": 1, "explicit": 2, "none_reported": 3}
# Column order of each row in jobs.json; the page reads rows by these positions.
COLUMNS = [
    "id",
    "title",
    "company",
    "location",
    "work_model",
    "level",
    "posted",
    "url",
    "tracks",
    "category",
    "sponsorship",
    "first_seen",
    "is_new",
    "role",
]
ROLE_INDEX = {rid: i for i, (rid, _) in enumerate(ROLES)}
SPONSOR_LABEL = {
    "unknown": "",
    "historical": "sponsored before",
    "explicit": "stated in posting",
    "none_reported": "not offered",
}
CSV_COLUMNS = [
    "title",
    "company",
    "location",
    "role",
    "field",
    "job_type",
    "work_model",
    "level",
    "posted_date",
    "h1b_sponsorship",
    "url",
    "first_seen_at",
]


def _listings(out_dir: Path, manifest: Manifest) -> list[Listing]:
    rows: list[Listing] = []
    for entry in manifest.files.job_shards:
        doc = json.loads((out_dir / entry.name).read_bytes())
        rows.extend(Listing.model_validate(x) for x in doc["listings"])
    return rows


def board_data(listings: list[Listing], manifest: Manifest) -> dict[str, Any]:
    """Open listings only, newest posting first, as compact rows plus lookup tables."""
    active = [x for x in listings if x.is_active_upstream]
    active.sort(
        key=lambda x: (x.posted_date or x.first_seen_at.date().isoformat(), x.first_seen_at, x.id), reverse=True
    )
    categories: list[str] = []
    index: dict[str, int] = {}
    rows = []
    for x in active:
        cat = next((m.category for m in x.sources if m.category and m.category != "unknown"), "")
        if cat and cat not in index:
            index[cat] = len(categories)
            categories.append(cat)
        tracks = 0
        for m in x.sources:
            tracks |= TRACK_BITS.get(m.role_track, 0)
        rows.append(
            [
                x.id,
                x.title,
                x.company,
                x.location if x.location != "unknown" else "",
                x.work_model if x.work_model != "unknown" else "",
                x.level if x.level != "unknown" else "",
                x.posted_date or "",
                x.url or "",
                tracks,
                index.get(cat, -1),
                SPONSOR_CODE[x.sponsorship],
                x.first_seen_at.isoformat().replace("+00:00", "Z"),
                0 if x.is_baseline_record else 1,
                ROLE_INDEX[classify_role(x.title)],
            ]
        )
    return {
        "schema": "job-board-1",
        "generated_at": manifest.generated_at.isoformat().replace("+00:00", "Z"),
        "columns": COLUMNS,
        "categories": categories,
        "roles": [list(r) for r in ROLES],
        "hidden_by_default": [FRONTLINE],
        "jobs": rows,
        "counts": {"open": len(rows), "sources": manifest.counts.sources_total - manifest.counts.sources_non_feed},
    }


def board_csv(data: dict[str, Any]) -> bytes:
    """Every open job as plain CSV, for spreadsheets and imports."""
    at = {c: i for i, c in enumerate(data["columns"])}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    sponsor = {v: k for k, v in SPONSOR_CODE.items()}
    for r in data["jobs"]:
        kinds = [k for k, bit in (("internship", 1), ("new grad", 2), ("experienced", 4)) if r[at["tracks"]] & bit]
        w.writerow(
            [
                r[at["title"]],
                r[at["company"]],
                r[at["location"]],
                LABELS[ROLES[r[at["role"]]][0]],
                data["categories"][r[at["category"]]] if r[at["category"]] >= 0 else "",
                "; ".join(kinds),
                r[at["work_model"]],
                r[at["level"]],
                r[at["posted"]],
                SPONSOR_LABEL[sponsor[r[at["sponsorship"]]]],
                r[at["url"]],
                r[at["first_seen"]],
            ]
        )
    return buf.getvalue().encode("utf-8")


def build_site(out_dir: Path, site_dir: Path, now: datetime | None = None) -> dict[str, Any]:
    """Copy the pages and write data/jobs.json from the bundle in out_dir."""
    manifest = Manifest.model_validate_json((out_dir / MANIFEST_FILE).read_bytes())
    data = board_data(_listings(out_dir, manifest), manifest)
    if site_dir.exists():
        shutil.rmtree(site_dir)
    shutil.copytree(WEB, site_dir)
    (site_dir / "data").mkdir()
    (site_dir / "data" / "jobs.json").write_bytes(canonical_json(data))
    (site_dir / "data" / "jobs.csv").write_bytes(board_csv(data))
    (site_dir / ".nojekyll").write_text("")
    return {"open": data["counts"]["open"], "bytes": (site_dir / "data" / "jobs.json").stat().st_size}
