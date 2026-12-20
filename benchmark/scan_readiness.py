"""Independent agent-readiness scores for each benchmark domain, from isitagentready.com.

    uv run python benchmark/scan_readiness.py [--domains jobsboard.dev,www.linkedin.com]

Sends only the public domain name to POST https://isitagentready.com/api/scan, one request per domain, 5 s apart.
Keeps only the level/score fields of the answer (never page content) and writes benchmark/results/readiness.json.
The response format is not documented to us: any field it does not recognize is recorded as missing, not guessed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

HERE = Path(__file__).resolve().parent
API = "https://isitagentready.com/api/scan"
SPACING_SECONDS = 5.0
KEEP = ("level", "score", "grade", "max_level", "maxLevel")


def domains_from_targets() -> list[str]:
    targets = json.loads((HERE / "targets.json").read_text())["targets"]
    return sorted({urlsplit(t["url"]).hostname for t in targets if t.get("url")})


def scan(client: httpx.Client, domain: str) -> dict:
    try:
        r = client.post(API, json={"url": f"https://{domain}"})
    except httpx.HTTPError as exc:
        return {"domain": domain, "status": "error", "note": type(exc).__name__}
    row = {"domain": domain, "status": f"http_{r.status_code}"}
    if r.status_code == 200:
        try:
            data = r.json()
        except ValueError:
            return {**row, "note": "response was not JSON"}
        if isinstance(data, dict):
            row.update({k: data[k] for k in KEEP if isinstance(data.get(k), int | float | str)})
        row["status"] = "ok" if any(k in row for k in KEEP) else "unrecognized_response"
    return row


def run(client: httpx.Client, domains: list[str], sleep=time.sleep) -> list[dict]:
    rows = []
    for i, d in enumerate(domains):
        if i:
            sleep(SPACING_SECONDS)
        rows.append(scan(client, d))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--domains", help="comma-separated domains (default: every configured target host)")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args(argv)
    domains = a.domains.split(",") if a.domains else domains_from_targets()
    with httpx.Client(headers={"User-Agent": "JobsBoardDevBenchmark/1.0"}, timeout=60.0) as client:
        rows = run(client, domains)
    a.out.mkdir(parents=True, exist_ok=True)
    doc = {"generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": API, "results": rows}
    (a.out / "readiness.json").write_text(json.dumps(doc, indent=2) + "\n")
    json.dump(rows, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
