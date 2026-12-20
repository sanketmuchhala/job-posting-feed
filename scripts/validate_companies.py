"""Validate data/companies.csv, and optionally probe boards live.

    uv run python scripts/validate_companies.py data/companies.csv            # format only (no network)
    uv run python scripts/validate_companies.py data/companies.csv --probe    # + live check of every row
    uv run python scripts/validate_companies.py --diff-only --base origin/main --markdown out.md
        # format + live check of the rows added or changed since BASE (used by pr-company-check.yml)

Format checks: header, unique company_slug, unique (provider, token), allowed providers / tiers / sectors,
token shape, https careers_url. Live checks reuse ingest.verify_companies.verify (the pipeline's own
workers, robots.txt honoured, ≤2 requests/s per host). Exit 1 on any format error or failed probe.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest import roster  # noqa: E402

PASSING = {"verified", "needs_review"}


def changed_rows(path: Path, base: str) -> list[roster.Row]:
    """Rows of PATH that are new or different compared with git BASE."""
    rel = path.resolve().relative_to(roster.ROOT)
    try:
        old_text = subprocess.run(["git", "show", f"{base}:{rel.as_posix()}"], cwd=roster.ROOT, check=True,
                                  capture_output=True, text=True).stdout
    except subprocess.CalledProcessError:
        old_text = ""
    old = set(old_text.splitlines()[1:])
    current = path.read_text().splitlines()
    keep = {line for line in current[1:] if line not in old}
    return [r for r, line in zip(roster.read(path), current[1:], strict=True) if line in keep]


def probe(rows: list[roster.Row]) -> list[dict]:
    from ingest.http import PoliteClient
    from ingest.verify_companies import verify

    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    client = PoliteClient()
    out = []
    try:
        for row in rows:
            r = verify(client, roster.to_company(row), "candidate", now)
            out.append({"row": row, "status": r.status, "http": r.http, "jobs": r.jobs, "cs_jobs": r.cs_jobs,
                        "reasons": "; ".join(r.reasons)})
    finally:
        client.close()
    return out


def markdown(errors: list[str], results: list[dict], scope: str) -> str:
    lines = ["### Company roster check", ""]
    if errors:
        lines += ["**Format errors:**", ""] + [f"- {e}" for e in errors] + [""]
    else:
        lines += ["Format: OK", ""]
    if results:
        lines += [f"Live probe ({scope}):", "",
                  "| company_slug | provider | token | status | HTTP | open jobs | CS jobs | notes |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in results:
            row = r["row"]
            lines.append(f"| {row.company_slug} | {row.ats_provider} | {row.board_token} | {r['status']} | {r['http']} "
                         f"| {r['jobs']} | {r['cs_jobs']} | {r['reasons']} |")
    elif not errors:
        lines.append(f"No rows to probe ({scope}).")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", nargs="?", type=Path, default=roster.DEFAULT_CSV)
    ap.add_argument("--probe", action="store_true", help="live-check every row")
    ap.add_argument("--diff-only", action="store_true", help="live-check only rows changed since --base")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--markdown", type=Path, help="also write a Markdown report (PR comment)")
    args = ap.parse_args(argv)

    try:
        rows = roster.read(args.path)
    except (ValueError, OSError) as e:
        print(f"ERROR {e}")
        return 1
    errors = roster.validate(rows)
    for e in errors:
        print(f"ERROR {e}")
    targets: list[roster.Row] = []
    scope = "none"
    if not errors and args.diff_only:
        targets, scope = changed_rows(args.path, args.base), f"rows changed since {args.base}"
    elif not errors and args.probe:
        targets, scope = rows, "all rows"
    results = probe(targets) if targets else []
    for r in results:
        print(f"{r['status']:12} {r['row'].ats_provider}/{r['row'].board_token}: jobs={r['jobs']} cs={r['cs_jobs']} "
              f"{r['reasons']}")
    failed = [r for r in results if r["status"] not in PASSING]
    if args.markdown:
        args.markdown.write_text(markdown(errors, results, scope))
    print(f"{len(rows)} rows; {len(errors)} format errors; probed {len(results)}, failed {len(failed)}")
    return 1 if errors or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
