"""ingest.cycle and ingest.railway_loop against an in-memory fake of the GitHub API (no network)."""

import base64
import csv
import io
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from db.pack import pack
from db.store import DB, migrate
from ingest import cycle as cyc
from ingest.github_store import GitHubStore
from ingest.railway_loop import Loop
from ingest.run import ingest
from tests.conftest import NOW
from tests.fakes import FakeWeb
from tests.test_workday import CO, routes

REPO = "owner/jobboard"


class FakeGitHub:
    """Release 'data' with assets, repository files, workflow dispatches."""

    def __init__(self):
        self.assets, self.files, self.dispatched, self.next_id = {}, {}, [], 1
        self.on_list = None  # hook: called on each release listing

    def add(self, name, data):
        self.assets[name] = (self.next_id, data)
        self.next_id += 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path == f"/repos/{REPO}/releases/tags/data":
            if self.on_list:
                self.on_list(self)
            return httpx.Response(200, json={"id": 7, "assets": [
                {"id": i, "name": n, "size": len(d), "browser_download_url": f"https://dl.test/{n}"}
                for n, (i, d) in self.assets.items()]})
        if request.url.host == "dl.test":
            return httpx.Response(200, content=self.assets[path.lstrip("/")][1])
        if path == f"/repos/{REPO}/releases/7/assets" and method == "POST":
            self.add(request.url.params["name"], request.content)
            return httpx.Response(201, json={})
        if path.startswith(f"/repos/{REPO}/releases/assets/") and method == "DELETE":
            aid = int(path.rsplit("/", 1)[1])
            self.assets = {n: v for n, v in self.assets.items() if v[0] != aid}
            return httpx.Response(204)
        if path.startswith(f"/repos/{REPO}/contents/"):
            name = path.split("/contents/", 1)[1]
            if method == "GET":
                if name not in self.files:
                    return httpx.Response(404, json={})
                return httpx.Response(200, json={"sha": f"s{len(self.files[name])}",
                                                 "content": base64.b64encode(self.files[name].encode()).decode()})
            body = json.loads(request.content)
            self.files[name] = base64.b64decode(body["content"]).decode()
            return httpx.Response(200, json={"commit": {"sha": "c1"}})
        if path.endswith("/dispatches"):
            self.dispatched.append(path.split("/workflows/")[1].split("/")[0])
            return httpx.Response(204)
        return httpx.Response(404, json={"path": path})

    def store(self, token="t"):
        return GitHubStore(REPO, token, httpx.Client(transport=httpx.MockTransport(self.handler)))

    def history(self):
        rows = []
        for text in self.files.values():
            rows += list(csv.DictReader(io.StringIO(text)))
        return rows


def _seed(tmp_path, fake, n=10):
    db = DB(f"sqlite:///{tmp_path / 'seed.db'}")
    migrate(db)
    ingest(db, FakeWeb(routes(n)).client(), [CO], now=lambda: NOW)
    db.close()
    pack(tmp_path / "seed.db", tmp_path / "main-20270101T0000Z.db.xz")
    fake.add("main-20270101T0000Z.db.xz", (tmp_path / "main-20270101T0000Z.db.xz").read_bytes())


def _run(fake, tmp_path, n=12, **kw):
    clock = iter([NOW + timedelta(hours=6)] * 3)
    return cyc.run_cycle(fake.store(), tmp_path / "work", "github", companies=[CO],
                         client=FakeWeb(routes(n)).client(), now=lambda: next(clock), **kw)


def test_cycle_stores_new_copies_commits_history_and_publishes(tmp_path):
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    r = _run(fake, tmp_path)
    assert r.outcome == "stored"
    stamp = (NOW + timedelta(hours=6)).strftime("%Y%m%dT%H%MZ")
    names = sorted(fake.assets)
    assert names == [f"archive-{stamp}.db.xz", "main-20270101T0000Z.db.xz", f"main-{stamp}.db.xz"]
    assert fake.dispatched == ["jobboard.yml"]
    (row,) = fake.history()
    assert row["source"] == "github" and row["outcome"] == "stored" and row["jobs_new"] == "2"
    assert row["active_jobs"] == "12" and row["stored_as"] == f"main-{stamp}.db.xz"
    assert list(fake.files) == [f"data/history/{(NOW + timedelta(hours=6)):%Y-%m-%d}.csv"]
    assert DB(f"sqlite:///{r.main_db}").query("SELECT COUNT(*) FROM jobs") == [(12,)]


def test_cycle_yields_to_a_copy_stored_meanwhile(tmp_path):
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    calls = {"n": 0}

    def other_scraper_finishes(f):  # first listing: start; second listing: someone stored a newer copy
        calls["n"] += 1
        if calls["n"] == 2:
            f.add("main-20270101T0500Z.db.xz", f.assets["main-20270101T0000Z.db.xz"][1])

    fake.on_list = other_scraper_finishes
    r = _run(fake, tmp_path)
    assert r.outcome == "superseded"
    assert sorted(fake.assets) == ["main-20270101T0000Z.db.xz", "main-20270101T0500Z.db.xz"]  # nothing uploaded
    assert fake.dispatched == [] and fake.history()[0]["outcome"] == "superseded"


def test_cycle_refuses_to_start_without_stored_data(tmp_path):
    fake = FakeGitHub()
    r = _run(fake, tmp_path)
    assert r.outcome == "failed" and fake.assets == {}
    assert "refusing to start empty" in fake.history()[0]["note"]


def test_cycle_failure_uploads_nothing(tmp_path, monkeypatch):
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    monkeypatch.setattr(cyc, "archive", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    r = _run(fake, tmp_path)
    assert r.outcome == "failed" and list(fake.assets) == ["main-20270101T0000Z.db.xz"]
    assert fake.dispatched == []


def test_prune_keeps_the_newest(tmp_path):
    fake = FakeGitHub()
    for h in range(10):
        fake.add(f"main-20270101T{h:02d}00Z.db.xz", b"x")
    gone = fake.store().prune("main", 8)
    assert gone == ["main-20270101T0000Z.db.xz", "main-20270101T0100Z.db.xz"] and len(fake.assets) == 8


def test_railway_loop_serves_newest_and_collects_in_its_slots(tmp_path):
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    t = {"now": datetime(2027, 1, 1, 5, 0, tzinfo=UTC)}
    serve = tmp_path / "serve.db"
    loop = Loop(fake.store(), tmp_path / "work", serve, {0, 6, 12, 18}, 23, 600, None, now=lambda: t["now"])
    loop.tick(0)  # 05:00: not a slot; first refresh downloads the stored copy
    assert loop.served == "main-20270101T0000Z.db.xz" and DB(f"sqlite:///{serve}").query(
        "SELECT COUNT(*) FROM jobs") == [(10,)]
    assert fake.history() == []
    t["now"] = datetime(2027, 1, 1, 6, 10, tzinfo=UTC)
    assert loop.due_slot() is None  # before minute 23
    t["now"] = datetime(2027, 1, 1, 6, 30, tzinfo=UTC)
    assert loop.due_slot() == "2027-01-01T06"
    loop.done_slots.add("2027-01-01T06")
    assert loop.due_slot() is None  # once per slot


def test_railway_loop_without_token_only_serves(tmp_path, caplog):
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    loop = Loop(fake.store(token=""), tmp_path / "work", tmp_path / "serve.db", {6}, 0, 600, None,
                now=lambda: datetime(2027, 1, 1, 6, 30, tzinfo=UTC))
    loop.tick(0)
    assert loop.served and fake.history() == [] and "JOBBOARD_GITHUB_TOKEN" in caplog.text


@pytest.fixture(autouse=True)
def _no_real_github(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("JOBBOARD_GITHUB_TOKEN", raising=False)


def test_railway_serves_a_stored_database_that_is_behind_the_code(tmp_path):
    """A deploy that adds a migration must keep the API up: the served local copy is migrated, rows kept."""
    from db.store import pending_migrations
    fake = FakeGitHub()
    _seed(tmp_path, fake)
    old = DB(f"sqlite:///{tmp_path / 'seed.db'}")
    last = old.query("SELECT MAX(version) FROM schema_migrations")[0][0]
    old.execute("DELETE FROM schema_migrations WHERE version = ?", (last,))  # pretend the newest one is missing
    for stmt in ("DROP INDEX IF EXISTS jobs_lineage", "DROP INDEX IF EXISTS jobs_lineage_pending",
                 "DROP TABLE job_reopens", "DROP TABLE pipeline_meta"):
        old.execute(stmt)
    for col in ("lineage_id", "lineage_loc", "simhash", "missed_polls", "repost_count_90d", "stack_tags",
                "ai_coding_tools"):
        old.execute(f"ALTER TABLE jobs DROP COLUMN {col}")
    old.commit()
    assert pending_migrations(old)
    old.close()
    pack(tmp_path / "seed.db", tmp_path / "main-20270101T0100Z.db.xz")
    fake.add("main-20270101T0100Z.db.xz", (tmp_path / "main-20270101T0100Z.db.xz").read_bytes())
    serve = tmp_path / "serve.db"
    loop = Loop(fake.store(token=""), tmp_path / "work", serve, {6}, 0, 600, None,
                now=lambda: datetime(2027, 1, 1, 5, 0, tzinfo=UTC))
    loop.tick(0)
    served = DB(f"sqlite:///{serve}")
    assert pending_migrations(served) == [] and served.query("SELECT COUNT(*) FROM jobs") == [(10,)]
