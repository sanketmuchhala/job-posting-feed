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
