"""Workflow guarantees: one writer (Collect jobs) storing data in the repository's release, a UI deploy that
never collects, and nothing that needs a paid service or a database credential."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github/workflows'


def workflow(name):
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def test_deploy_workflow_publishes_but_never_collects():
    deploy = workflow('jobboard.yml')
    assert set(deploy['on']) == {'push', 'workflow_dispatch'}
    source = (WORKFLOWS / 'jobboard.yml').read_text()
    for writer in ('ingest.collect', 'ingest.cycle', 'ingest.run', 'refresh.', 'release upload', 'delete-asset'):
        assert writer not in source, writer
    assert 'gh release download data' in source and 'python -m ingest.export' in source
    assert 'JOBBOARD_API_BASE' in source and 'if base:' in source  # the API is optional


def test_github_scraper_runs_the_shared_cycle():
    collect = workflow('collect-jobs.yml')
    assert set(collect['on']) == {'schedule', 'workflow_dispatch'}
    source = (WORKFLOWS / 'collect-jobs.yml').read_text()
    assert 'python -m ingest.cycle --source github' in source
    assert collect['concurrency']['cancel-in-progress'] == 'false'
    writers = sorted(p.name for p in WORKFLOWS.glob('*.yml') if 'ingest.cycle' in p.read_text())
    assert writers == ['collect-jobs.yml']


def test_railway_runs_the_same_cycle():
    docker = (ROOT / 'Dockerfile.api').read_text()
    loop = (ROOT / 'ingest/railway_loop.py').read_text()
    assert 'ingest.railway_loop' in docker and 'from ingest.cycle import run_cycle' in loop
    assert 'run_cycle(self.gh, self.workdir, "railway"' in loop


def test_cycle_uploads_before_pruning_and_dispatches_the_publisher():
    src = (ROOT / 'ingest/cycle.py').read_text()
    assert src.index('gh.upload(out_main)') < src.index('gh.prune(') < src.index('gh.dispatch("jobboard.yml")')
    assert 'superseded' in src and 'refusing to start empty' in src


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
