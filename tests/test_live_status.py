from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from api.app import make_app
from ingest import collect, state
from tests.test_api import _Borrowed, call


def status(db):
    return call(make_app(open_db=lambda: _Borrowed(db)), '/api/status')


def test_unknown_status_is_stale_and_read_only(db):
    before = db.conn.total_changes
    code, headers, body = status(db)
    assert code.startswith('200')
    assert body['revision'] == 0 and body['data_updated_at'] is None and body['stale']
    assert db.conn.total_changes == before
    assert headers['Cache-Control'] == 'public, max-age=60'


def test_completion_and_failure_preserve_last_good_time(db):
    state.started(db)
    state.completed(db, SimpleNamespace(boards_ok=1, boards_failed=0))
    good = status(db)[2]
    assert good['revision'] == 1 and good['health'] == 'healthy' and not good['stale']
    state.started(db)
    state.completed(db, SimpleNamespace(boards_ok=0, boards_failed=2))
    bad = status(db)[2]
    assert bad['health'] == 'failed' and bad['revision'] == 1
    assert bad['data_updated_at'] == good['data_updated_at']


def test_old_collection_is_stale(db):
    db.execute("UPDATE collection_state SET last_successful_at = ? WHERE id = 1", ('2020-01-01T00:00:00Z',))
    db.commit()
    assert status(db)[2]['stale']


def test_revision_published_after_backfill_and_expiry(db, monkeypatch):
    steps = []
    report = SimpleNamespace(boards_ok=1, boards_failed=0)
    monkeypatch.setattr(collect, 'ingest', lambda *args, **kwargs: report)

    def step(name):
        assert status(db)[2]['revision'] == 0
        steps.append(name)
    monkeypatch.setattr(collect, 'backfill_classify', lambda *args: step('classify'))
    monkeypatch.setattr(collect, 'backfill_enrich', lambda *args, **kwargs: step('enrich'))
    monkeypatch.setattr(collect, 'refresh', lambda *args, **kwargs: step('expiry'))
    collect.collect(db, None, [], check_expiry=True)
    assert steps == ['classify', 'enrich', 'expiry']
    assert status(db)[2]['revision'] == 1


def test_failed_backfill_does_not_advance_revision(db, monkeypatch):
    monkeypatch.setattr(collect, 'ingest', lambda *args, **kwargs: SimpleNamespace(boards_ok=1, boards_failed=0))

    def boom(*args):
        raise RuntimeError('test failure')
    monkeypatch.setattr(collect, 'backfill_classify', boom)
    with pytest.raises(RuntimeError):
        collect.collect(db, None, [])
    assert status(db)[2]['revision'] == 0 and status(db)[2]['health'] == 'failed'


def test_status_never_reports_response_time_as_collection_time(db):
    generated = datetime.now(UTC)
    body = status(db)[2]
    assert body['data_updated_at'] is None
    assert generated.tzinfo is not None
