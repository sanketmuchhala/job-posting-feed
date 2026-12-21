"""Deterministic enrichment of a stored job: seniority (with classification), location, work mode,
salary and visa sponsorship. No network, no external services. ENRICH_VERSION changes whenever the
output for the same input can change, so `python -m ingest.backfill` knows what to recompute."""

from __future__ import annotations

import json

from ingest.enrich.location import parse_locations
from ingest.enrich.salary import salary
from ingest.enrich.stack import ai_coding_tools, stack_tags
from ingest.enrich.visa import visa
from ingest.enrich.work_mode import work_mode

ENRICH_VERSION = "1.4"  # 1.1: canonical city names; 1.2: "150,000 USD - 190,000 USD"; 1.3: stack/AI tags;
# 1.4: AI tools: "MCP" needs context within 120 chars (not the whole sentence), customer lists do not count


def enrich(title: str, location: str, description: str, structured: dict | None) -> dict:
    places = parse_locations(location, structured)
    primary = places[0]
    mode, mode_ev = work_mode(structured, location, title, description)
    if mode == "unknown" and primary.remote:
        mode, mode_ev = "remote", f"location: {location[:80]}"
    pay = salary(structured, description)
    v = visa(description)
    return {
        "city": primary.city,
        "region": primary.region,
        "country": primary.country,
        "remote_scope": primary.remote_scope if mode == "remote" else None,
        "work_mode": mode,
        "work_mode_evidence": mode_ev or None,
        "salary_min": pay.min if pay else None,
        "salary_max": pay.max if pay else None,
        "salary_currency": pay.currency if pay else None,
        "salary_period": pay.period if pay else None,
        "salary_text": pay.text if pay else None,
        "salary_source": pay.source if pay else None,
        "visa_sponsorship": v.status,
        "visa_evidence": " | ".join(v.evidence) or None,
        "stack_tags": json.dumps(stack_tags(title, description)),
        "ai_coding_tools": json.dumps(ai_coding_tools(title, description)),
        "enrich_version": ENRICH_VERSION,
        "locations": [
            {"position": i, "raw": p.raw[:300], "city": p.city, "region": p.region, "country": p.country,
             "remote": int(p.remote)}
            for i, p in enumerate(places[:20])
        ],
    }
