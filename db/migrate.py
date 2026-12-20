"""Apply pending schema migrations explicitly (the API never migrates on its own).

    uv run python -m db.migrate [--database-url URL] [--check]

--check lists pending migrations and exits 1 if any, without changing anything.
Use an admin/migration credential here, not the API's read-only role.
"""

from __future__ import annotations

import argparse
import os
import sys

from db.store import DB, DEFAULT_URL, migrate, pending_migrations


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="db.migrate")
    ap.add_argument("--database-url")
    ap.add_argument("--check", action="store_true", help="only report pending migrations")
    args = ap.parse_args(argv)
    db = DB(args.database_url or os.environ.get("DATABASE_URL") or DEFAULT_URL)
    try:
        if args.check:
            pending = pending_migrations(db)
            print("pending: " + (", ".join(pending) if pending else "none"))
            return 1 if pending else 0
        applied = migrate(db)
        print("applied: " + (", ".join(applied) if applied else "none (schema is current)"))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
