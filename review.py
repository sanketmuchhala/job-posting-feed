"""Review CS classifications.

    uv run python -m review queue [--company X] [--ats greenhouse] [--title "engineer"] [--max-confidence 0.7]
    uv run python -m review show JOB_ID
    uv run python -m review assign JOB_ID SUBCATEGORY [--note "..."]      # for a job in the review queue
    uv run python -m review override JOB_ID SUBCATEGORY --note "..."      # for any job; a note is required
    uv run python -m review non-cs JOB_ID [--note "..."]
    uv run python -m review clear JOB_ID                                   # remove an override
    uv run python -m review reclassify JOB_ID
    uv run python -m review reclassify-all [--batch 500] [--resume-after JOB_ID] [--stale-only]
    uv run python -m review backfill [--dry-run] [--batch 500]             # only never-classified / old-version rows
    uv run python -m review stats

Overrides are stored separately and win over the rules on every later run.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime

from db import classification as cls
from db.store import connect
from ingest.classify import CLASSIFIED, NON_CS


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _print_job(db, jid: str) -> None:
    cols = ("id", "company", "title", "location", "ats", "status", "apply_url", "category", "subcategory",
            "classification_status", "classification_confidence", "classification_source", "classification_version",
            "seniority", "classification_evidence")
    rows = db.query(f"SELECT {', '.join(cols)} FROM jobs WHERE id = ?", (jid,))
    if not rows:
        raise cls.ReviewError(f"no job {jid}")
    rec = dict(zip(cols, rows[0], strict=True))
    rec["classification_evidence"] = json.loads(rec["classification_evidence"] or "null")
    ov = db.query("SELECT status, subcategory, note, updated_at FROM classification_overrides WHERE job_id = ?", (jid,))
    rec["override"] = dict(zip(("status", "subcategory", "note", "updated_at"), ov[0], strict=True)) if ov else None
    print(json.dumps(rec, indent=2))


def _run_batches(db, args, stale_only: bool, dry_run: bool) -> int:
    after, total, changed = args.resume_after, 0, 0
    while True:
        changes, last = cls.reclassify_batch(db, _now(), after=after, batch=args.batch, stale_only=stale_only,
                                             dry_run=dry_run)
        if not last:
            break
        for c in changes[: args.show]:
            print(f"  {c['id']}  {c['from']} -> {c['to']}  {c['title']!r}")
        changed += len(changes)
        total += 1
        after = last
        if not dry_run:
            print(f"batch {total} done, resume with --resume-after {last}", file=sys.stderr)
    print(f"{'would change' if dry_run else 'changed'}: {changed} job(s) in {total} batch(es)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="review", description="Review CS classifications.")
    ap.add_argument("--database-url", default=None)
    sp = ap.add_subparsers(dest="cmd", required=True)

    q = sp.add_parser("queue", help="list jobs awaiting review, lowest confidence first")
    q.add_argument("--company", default="")
    q.add_argument("--ats", default="")
    q.add_argument("--title", default="")
    q.add_argument("--max-confidence", type=float, default=None)
    q.add_argument("--status", default="uncategorized", help="classification status (default uncategorized)")
    q.add_argument("--limit", type=int, default=50)

    sp.add_parser("show").add_argument("job_id")
    for name in ("assign", "override"):
        p = sp.add_parser(name)
        p.add_argument("job_id")
        p.add_argument("subcategory")
        p.add_argument("--note", default="", required=(name == "override"))
    p = sp.add_parser("non-cs")
    p.add_argument("job_id")
    p.add_argument("--note", default="")
    sp.add_parser("clear").add_argument("job_id")
    sp.add_parser("reclassify").add_argument("job_id")
    for name in ("reclassify-all", "backfill"):
        p = sp.add_parser(name)
        p.add_argument("--batch", type=int, default=500)
        p.add_argument("--resume-after", default="")
        p.add_argument("--show", type=int, default=20, help="print at most this many changes per batch")
        if name == "reclassify-all":
            p.add_argument("--stale-only", action="store_true")
        p.add_argument("--dry-run", action="store_true")
    sp.add_parser("stats")

    args = ap.parse_args(argv)
    db = connect(args.database_url)
    try:
        if args.cmd == "queue":
            f = cls.QueueFilter(args.company, args.ats, args.title, args.max_confidence, args.status, args.limit)
            for jid, company, title, status, conf, ev in cls.queue(db, f):
                cand = (json.loads(ev or "{}") or {}).get("candidate")
                guess = f" guess={cand['subcategory']}" if cand else ""
                print(f"{jid}  {conf if conf is not None else '-':>4}  {status:13} {company} | {title}{guess}")
        elif args.cmd == "show":
            _print_job(db, args.job_id)
        elif args.cmd in ("assign", "override"):
            if args.cmd == "assign":
                ((status,),) = db.query("SELECT classification_status FROM jobs WHERE id = ?", (args.job_id,)) or [
                    (None,)]
                if status is None:
                    raise cls.ReviewError(f"no job {args.job_id}")
                if status == CLASSIFIED:
                    raise cls.ReviewError("job is already classified by the rules; use `override` with a --note")
            cls.set_override(db, args.job_id, CLASSIFIED, _now(), args.subcategory, args.note)
            print(f"{args.job_id} -> {args.subcategory} (override)")
        elif args.cmd == "non-cs":
            cls.set_override(db, args.job_id, NON_CS, _now(), note=args.note)
            print(f"{args.job_id} -> non_cs (override)")
        elif args.cmd == "clear":
            print("override removed" if cls.clear_override(db, args.job_id, _now()) else "no override; reclassified")
        elif args.cmd == "reclassify":
            ((title,),) = db.query("SELECT title FROM jobs WHERE id = ?", (args.job_id,)) or [(None,)]
            if title is None:
                raise cls.ReviewError(f"no job {args.job_id}")
            print(cls.apply(db, args.job_id, title, _now()))
            db.commit()
        elif args.cmd == "reclassify-all":
            return _run_batches(db, args, stale_only=args.stale_only, dry_run=args.dry_run)
        elif args.cmd == "backfill":
            return _run_batches(db, args, stale_only=True, dry_run=args.dry_run)
        elif args.cmd == "stats":
            print(json.dumps(cls.stats(db), indent=2))
    except cls.ReviewError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
