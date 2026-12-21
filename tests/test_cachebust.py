"""ingest/cachebust.py: every same-site CSS/JS reference and module import carries the content version."""

from ingest import cachebust


def _site(tmp_path):
    (tmp_path / "assets" / "js").mkdir(parents=True)
    (tmp_path / "assets" / "styles.css").write_text("body{}")
    (tmp_path / "assets" / "js" / "main.js").write_text(
        'import { a } from "./app.js";\nimport { B } from "../../config.js";\n')
    (tmp_path / "assets" / "js" / "app.js").write_text("export const a = 1;\n")
    (tmp_path / "config.js").write_text("export const B = 1;\n")
    (tmp_path / "index.html").write_text(
        '<link rel="stylesheet" href="assets/styles.css"><script type="module" src="assets/js/main.js"></script>'
        '<script src="https://cdn.example/x.js"></script><a href="feeds/all.xml">x</a>')
    (tmp_path / "jobs" / "a").mkdir(parents=True)
    (tmp_path / "jobs" / "a" / "index.html").write_text('<link rel="stylesheet" href="/assets/styles.css">')
    return tmp_path


def test_references_and_imports_are_versioned(tmp_path):
    site = _site(tmp_path)
    v = cachebust.stamp(site)
    html = (site / "index.html").read_text()
    assert f'href="assets/styles.css?v={v}"' in html and f'src="assets/js/main.js?v={v}"' in html
    assert 'src="https://cdn.example/x.js"' in html and 'href="feeds/all.xml"' in html  # untouched
    assert f'href="/assets/styles.css?v={v}"' in (site / "jobs/a/index.html").read_text()
    js = (site / "assets/js/main.js").read_text()
    assert f'from "./app.js?v={v}"' in js and f'from "../../config.js?v={v}"' in js


def test_stamping_twice_changes_nothing(tmp_path):
    site = _site(tmp_path)
    cachebust.stamp(site)
    before = {f: f.read_text() for f in site.rglob("*") if f.is_file()}
    cachebust.stamp(site)
    assert before == {f: f.read_text() for f in site.rglob("*") if f.is_file()}


def test_version_changes_when_any_asset_changes(tmp_path):
    site = _site(tmp_path)
    v1 = cachebust.version(site)
    (site / "assets" / "styles.css").write_text("body{color:red}")
    assert cachebust.version(site) != v1
