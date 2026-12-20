"""The boards to ingest: data/companies.csv (see ingest/roster.py), or config/companies.yml when no CSV exists.

config/companies.yml is the original roster, kept for reference and for `ingest.verify_companies`; since
2026-12-20 the pipeline reads data/companies.csv, which holds every board from the YAML file plus newer ones.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ingest import roster
from ingest.base import Company

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "companies.yml"


def load_companies(path: Path | None = None) -> list[Company]:
    if path is None:
        path = roster.DEFAULT_CSV if roster.DEFAULT_CSV.exists() else DEFAULT_PATH
    if path.suffix == ".csv":
        rows = roster.read(path)
        errors = roster.validate(rows)
        if errors:
            raise ValueError(f"{path} is invalid:\n  " + "\n  ".join(errors[:20]))
        return [roster.to_company(r) for r in rows]
    data = yaml.safe_load(path.read_text()) or {}
    companies = []
    for ats, entries in data.items():
        for e in entries or []:
            if isinstance(e, str):
                e = {"slug": e}
            industry = str(e.get("industry") or "")
            companies.append(Company(ats=str(ats), slug=str(e["slug"]), name=str(e.get("name") or e["slug"]),
                                     industry=industry, max_jobs=int(e.get("max_jobs") or 0),
                                     board=str(e.get("board") or ""), sector=roster.sector_for(industry)))
    return companies
