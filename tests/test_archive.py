"""db.archive and db.pack: old closed jobs move to the archive atomically; live jobs never do."""

import sqlite3
from datetime import timedelta

import pytest

from db import archive as arc
from db.classification import set_override
from db.pack import pack, unpack
from db.store import DB, migrate
from ingest.run import ingest
from tests.conftest import NOW
from tests.fakes import FakeWeb
from tests.test_workday import CO, routes


def _main(path, n=10):
    db = DB(f"sqlite:///{path}")
    migrate(db)
    ingest(db, FakeWeb(routes(n)).client(), [CO], now=lambda: NOW)
    return db


def _age(db, ids, status, days):
    when = (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for i in ids:
        db.execute("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?", (status, when, i))
    db.execute("UPDATE ingest_log SET run_at = ?", (when,))
    db.commit()


def _q(path, sql):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_moves_only_old_closed_jobs_with_their_rows(tmp_path):
    main, archive = tmp_path / "main.db", tmp_path / "archive.db"
    db = _main(main)
    ids = [r[0] for r in db.query("SELECT id FROM jobs ORDER BY id")]
    old_closed, recent_closed, old_active = ids[:3], ids[3:5], ids[5:7]
    _age(db, old_closed, "closed", 45)
    _age(db, recent_closed, "expired", 10)
    _age(db, old_active, "active", 90)  # open listings stay, however old
    set_override(db, old_closed[0], "non_cs", NOW.isoformat(), note="test")
    db.close()

    r = arc.archive(str(main), str(archive), days=30, now=NOW)
    assert r.moved["jobs"] == 3 and r.moved["job_postings"] == 3 and r.moved["classification_overrides"] == 1
    assert r.moved["ingest_log"] >= 1
    assert sorted(i for (i,) in _q(archive, "SELECT id FROM jobs")) == sorted(old_closed)
    assert not set(i for (i,) in _q(main, "SELECT id FROM jobs")) & set(old_closed)
    assert _q(main, "SELECT COUNT(*) FROM jobs") == [(7,)]
    assert _q(main, "SELECT COUNT(*) FROM job_postings") == [(7,)]
    # identical rows, nothing lost on the way
    assert _q(archive, "SELECT COUNT(*) FROM job_postings WHERE job_id IN (SELECT id FROM jobs)") == [(3,)]
    assert _q(archive, "SELECT status FROM classification_overrides") == [("non_cs",)]
    # a second run moves nothing more
    assert sum(arc.archive(str(main), str(archive), days=30, now=NOW).moved.values()) == 0


def test_dry_run_and_failure_change_nothing(tmp_path, monkeypatch):
    main, archive = tmp_path / "main.db", tmp_path / "archive.db"
    db = _main(main)
    ids = [r[0] for r in db.query("SELECT id FROM jobs")]
    _age(db, ids[:4], "closed", 60)
    db.close()
    before = _q(main, "SELECT COUNT(*) FROM jobs")
    assert arc.archive(str(main), str(archive), now=NOW, dry_run=True).moved["jobs"] == 4
    assert _q(main, "SELECT COUNT(*) FROM jobs") == before and _q(archive, "SELECT COUNT(*) FROM jobs") == [(0,)]

    real = arc._cols

    def broken(con, schema, table):  # fail midway, after jobs were copied
        if table == "job_locations":
            raise RuntimeError("disk full")
        return real(con, schema, table)

    monkeypatch.setattr(arc, "_cols", broken)
    with pytest.raises(RuntimeError):
        arc.archive(str(main), str(archive), now=NOW)
    assert _q(main, "SELECT COUNT(*) FROM jobs") == before and _q(archive, "SELECT COUNT(*) FROM jobs") == [(0,)]


def test_pack_round_trip_keeps_rows_and_search(tmp_path):
    main = tmp_path / "main.db"
    _main(main).close()
    info = pack(main, tmp_path / "main.db.xz")
    assert info["jobs"] == 10 and info["packed_bytes"] < info["raw_bytes"]
    out = tmp_path / "restored.db"
    assert unpack(tmp_path / "main.db.xz", out)["jobs"] == 10
    assert _q(out, "SELECT id, title, apply_url FROM jobs ORDER BY id") == \
        _q(main, "SELECT id, title, apply_url FROM jobs ORDER BY id")
    assert _q(out, "SELECT COUNT(*) FROM jobs_fts WHERE jobs_fts MATCH 'distributed'") == [(10,)]
    # unpacked copy is writable: updates go through the FTS triggers without corruption
    con = sqlite3.connect(out)
    con.execute("UPDATE jobs SET title = 'Data Engineer' WHERE rowid = 1")
    con.commit()
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()


def test_pack_refuses_a_truncated_database(tmp_path):
    big, tiny = tmp_path / "big.db", tmp_path / "tiny.db"
    _main(big, 10).close()
    _main(tiny, 3).close()
    with pytest.raises(SystemExit, match="refusing"):
        pack(tiny, tmp_path / "x.xz", baseline=big)
    assert not (tmp_path / "x.xz").exists()
