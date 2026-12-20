"""Workflow guarantees: one writer (Collect jobs) storing data in the repository's release, a UI deploy that
never collects, and nothing that needs a paid service or a database credential."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github/workflows'


def workflow(name):
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def test_ui_workflow_cannot_collect():
    deploy = workflow('jobboard.yml')
    assert set(deploy['on']) == {'push', 'workflow_dispatch'}
    source = (WORKFLOWS / 'jobboard.yml').read_text()
    assert 'DATABASE_URL' not in source
    assert 'python -m ingest.' not in source and 'python -m refresh.' not in source
    assert 'JOBBOARD_API_BASE' in source and 'if base:' in source  # the API is optional


def test_collector_is_the_only_writer_and_stores_data_in_the_release():
    collect = workflow('collect-jobs.yml')
    assert set(collect['on']) == {'schedule', 'workflow_dispatch'}
    source = (WORKFLOWS / 'collect-jobs.yml').read_text()
    assert 'ingest.collect' in source and 'db.archive' in source
    assert 'gh release download data' in source and 'gh release upload data' in source
    assert '--baseline' in source  # shrink guard before replacing the stored copy
    assert 'refusing to start empty' in source
    # upload happens before pruning, so a failed upload never leaves the release without data
    assert source.index('gh release upload') < source.index('delete-asset')
    assert collect['concurrency']['cancel-in-progress'] == 'false'
    writers = sorted(p.name for p in WORKFLOWS.glob('*.yml') if 'ingest.collect' in p.read_text())
    assert writers == ['collect-jobs.yml']


def test_no_workflow_needs_a_hosted_database():
    for path in WORKFLOWS.glob('*.yml'):
        text = path.read_text()
        for word in ('COLLECTOR_DATABASE_URL', 'SNAPSHOT_DATABASE_URL', 'postgresql://', 'railway'):
            assert word not in text, (path.name, word)


def test_export_never_migrates(tmp_path):
    from db.store import DB
    from ingest.export import main

    url = f"sqlite:///{tmp_path / 'empty.db'}"
    assert main(["--database-url", url, "--out", str(tmp_path / "out"), "--data-only"]) == 1
    assert DB(url).query("SELECT name FROM sqlite_master WHERE name = 'schema_migrations'") == []
