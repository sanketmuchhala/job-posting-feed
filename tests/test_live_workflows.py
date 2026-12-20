"""Keep UI deployment and employer collection independent."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.load((ROOT / '.github/workflows' / name).read_text(), Loader=yaml.BaseLoader)


def test_ui_workflow_cannot_collect_or_read_production_database():
    deploy = workflow('jobboard.yml')
    assert set(deploy['on']) == {'push', 'workflow_dispatch'}
    source = (ROOT / '.github/workflows/jobboard.yml').read_text()
    assert 'COLLECTOR_DATABASE_URL' not in source
    assert 'DATABASE_URL:' not in source
    assert 'python -m ingest.' not in source and 'python -m refresh.' not in source
    assert 'workflow_run' not in deploy['on']
    assert 'JOBBOARD_API_BASE' in source


def test_collection_does_not_deploy_site():
    collect = workflow('collect-jobs.yml')
    assert set(collect['on']) == {'schedule', 'workflow_dispatch'}
    source = (ROOT / '.github/workflows/collect-jobs.yml').read_text()
    assert 'actions/deploy-pages' not in source and 'pages: write' not in source
    assert 'COLLECTOR_DATABASE_URL' in source and 'ingest.collect' in source
    assert len(collect['on']['schedule']) == 2


def test_snapshot_reads_only_as_the_read_only_role():
    snap = workflow('snapshot.yml')
    assert set(snap['on']) == {'schedule', 'workflow_dispatch'}
    source = (ROOT / '.github/workflows/snapshot.yml').read_text()
    assert 'SNAPSHOT_DATABASE_URL' in source and 'COLLECTOR_DATABASE_URL' not in source
    assert 'python -m ingest.export' in source and '--data-only' in source  # keeps the injected config.js
    for writer in ('ingest.run', 'ingest.collect', 'ingest.backfill', 'refresh.', 'db.migrate', 'db.copy_to_postgres'):
        assert writer not in source


def test_bootstrap_is_manual_only():
    boot = workflow('bootstrap-postgres.yml')
    assert set(boot['on']) == {'workflow_dispatch'}
    assert 'db.copy_to_postgres' in (ROOT / '.github/workflows/bootstrap-postgres.yml').read_text()


def test_export_never_migrates(tmp_path):
    from db.store import DB
    from ingest.export import main

    url = f"sqlite:///{tmp_path / 'empty.db'}"
    assert main(["--database-url", url, "--out", str(tmp_path / "out"), "--data-only"]) == 1
    assert DB(url).query("SELECT name FROM sqlite_master WHERE name = 'schema_migrations'") == []
