import json
from datetime import timedelta

from job_feed.publisher import build_bundle, write_bundle
from job_feed.site import COLUMNS, build_site
from tests.test_publisher import T0, state_with


def test_board_has_only_open_jobs_newest_first(tmp_path):
    s = state_with(30)
    ids = sorted(s.listings)
    s.listings[ids[0]].is_active_upstream = False
    s.listings[ids[0]].removed_from_source_at = T0
    s.listings[ids[1]].posted_date = "2027-01-02"
    s.listings[ids[1]].sponsorship = "explicit"
    write_bundle(build_bundle(s, T0, baseline_run=False), tmp_path / "out")
    info = build_site(tmp_path / "out", tmp_path / "site")
    data = json.loads((tmp_path / "site" / "data" / "jobs.json").read_text())
    col = {c: i for i, c in enumerate(COLUMNS)}
    rows = data["jobs"]
    assert info["open"] == len(rows) == 29
    assert ids[0] not in {r[col["id"]] for r in rows}  # removed upstream: not on the board
    assert rows[0][col["id"]] == ids[1] and rows[0][col["sponsorship"]] == 2
    assert rows[0][col["tracks"]] == 2 and data["categories"][rows[0][col["category"]]] == "Widgets"
    assert (tmp_path / "site" / "index.html").is_file() and (tmp_path / "site" / ".nojekyll").exists()
    assert (tmp_path / "site" / "assets" / "board.js").is_file()
    assert [r[0] for r in data["roles"]][-1] == "frontline" and data["hidden_by_default"] == ["frontline"]
    assert all(0 <= r[col["role"]] < len(data["roles"]) for r in rows)
    lines = (tmp_path / "site" / "data" / "jobs.csv").read_text().splitlines()
    assert lines[0].startswith("title,company,location,role,field,job_type") and len(lines) == 30
    assert "stated in posting" in lines[1] and "new grad" in lines[1]


def test_board_carries_no_internal_fields(tmp_path):
    s = state_with(5)
    write_bundle(build_bundle(s, T0 + timedelta(hours=1), baseline_run=False), tmp_path / "out")
    build_site(tmp_path / "out", tmp_path / "site")
    text = (tmp_path / "site" / "data" / "jobs.json").read_text()
    for internal in ("etag", "commit_sha", "snapshot", "collector"):
        assert internal not in text
    assert not (tmp_path / "site" / "data" / "collector-state.json").exists()
