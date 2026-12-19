from pathlib import Path

from job_feed.serve import WEB, DashboardHandler


def handler(out_dir: Path) -> DashboardHandler:
    h = DashboardHandler.__new__(DashboardHandler)  # no socket: only path mapping is under test
    h.out_dir, h.directory = out_dir, str(WEB)
    return h


def test_only_public_bundle_files_are_served(tmp_path):
    h = handler(tmp_path)
    assert h.translate_path("/data/manifest.json") == str(tmp_path / "manifest.json")
    assert h.translate_path("/data/jobs-001-0123abcd.json") == str(tmp_path / "jobs-001-0123abcd.json")
    for blocked in ("/data/collector-state.json", "/data/../pyproject.toml", "/data/%2e%2e/secrets.json",
                    "/data/jobs-1.json"):
        assert h.translate_path(blocked) == str(WEB / "__not_found__")


def test_pages_come_from_the_packaged_web_folder():
    h = handler(Path("out"))
    assert h.translate_path("/index.html") == str(WEB / "index.html")
    for page in ("index.html", "sources.html", "how-it-works.html", "assets/styles.css", "assets/theme.js"):
        assert (WEB / page).is_file()
