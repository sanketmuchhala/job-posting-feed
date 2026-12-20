"""Pack a SQLite job database for storage as a GitHub release asset, and unpack it again.

    uv run python -m db.pack pack data/main.db out/main.db.xz [--baseline previous.db]
    uv run python -m db.pack unpack main.db.xz data/main.db

pack: copies the database, empties the full-text index (derived data, about a third of the file),
VACUUMs, runs PRAGMA integrity_check and compresses with xz: ~205 MB becomes ~12 MB. With --baseline it
refuses to pack a database holding under half the baseline's jobs, so a broken run cannot replace the
stored data with an empty or truncated copy.
unpack: decompresses, rebuilds the full-text index (about a second) and checks integrity. Always unpack
before writing: the index triggers must see a complete index.
"""

from __future__ import annotations

import argparse
import lzma
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

PRESET = 3  # 3.5x faster than 6 on the 15-minute runner (300 MB: 10 s vs 34 s locally), ~30% larger file
MIN_RATIO = 0.5


def _jobs(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    finally:
        con.close()


def _check(con: sqlite3.Connection, path: Path) -> None:
    result = con.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise SystemExit(f"{path}: integrity_check failed: {result}")


def _has_fts(con: sqlite3.Connection) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'jobs_fts'").fetchone())


def pack(src: Path, out: Path, baseline: Path | None = None) -> dict:
    jobs = _jobs(src)
    if baseline is not None and baseline.exists():
        before = _jobs(baseline)
        if jobs < before * MIN_RATIO:
            raise SystemExit(f"{src} has {jobs} jobs, the stored copy {before}; refusing to pack so few")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "db"
        con = sqlite3.connect(src)
        dst = sqlite3.connect(work)
        con.backup(dst)  # consistent copy even if src has a journal
        con.close()
        if _has_fts(dst):
            dst.execute("INSERT INTO jobs_fts (jobs_fts) VALUES ('delete-all')")
            dst.commit()
        dst.execute("VACUUM")
        _check(dst, src)
        dst.close()
        with open(work, "rb") as f, lzma.open(out, "wb", preset=PRESET) as o:
            shutil.copyfileobj(f, o, 1 << 20)
        raw = work.stat().st_size
    return {"jobs": jobs, "raw_bytes": raw, "packed_bytes": out.stat().st_size}


def unpack(src: Path, out: Path) -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".partial")
    with lzma.open(src, "rb") as f, open(tmp, "wb") as o:
        shutil.copyfileobj(f, o, 1 << 20)
    con = sqlite3.connect(tmp)
    try:
        if _has_fts(con):
            con.execute("INSERT INTO jobs_fts (jobs_fts) VALUES ('rebuild')")
            con.commit()
        _check(con, src)
    finally:
        con.close()
    tmp.replace(out)
    return {"jobs": _jobs(out), "raw_bytes": out.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="db.pack")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("src", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--baseline", type=Path, help="the stored copy this replaces (shrink guard)")
    u = sub.add_parser("unpack")
    u.add_argument("src", type=Path)
    u.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "pack":
        r = pack(a.src, a.out, a.baseline)
        mb = (r["raw_bytes"] / 2**20, r["packed_bytes"] / 2**20)
        print(f"packed {a.src}: {r['jobs']} jobs, {mb[0]:.1f} MB -> {mb[1]:.1f} MB")
    else:
        r = unpack(a.src, a.out)
        print(f"unpacked {a.out}: {r['jobs']} jobs, {r['raw_bytes'] / 2**20:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
