"""Read config/companies.yml: the boards to ingest, grouped by ATS."""

from __future__ import annotations

from pathlib import Path

import yaml

from ingest.base import Company

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "companies.yml"


def load_companies(path: Path = DEFAULT_PATH) -> list[Company]:
    data = yaml.safe_load(path.read_text()) or {}
    companies = []
    for ats, entries in data.items():
        for e in entries or []:
            if isinstance(e, str):
                e = {"slug": e}
            companies.append(Company(ats=str(ats), slug=str(e["slug"]), name=str(e.get("name") or e["slug"]),
                                     industry=str(e.get("industry") or ""), max_jobs=int(e.get("max_jobs") or 0),
                                     board=str(e.get("board") or "")))
    return companies
