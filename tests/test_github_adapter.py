from datetime import timedelta

import httpx

from job_feed.github import MAX_WAIT_SECONDS
from job_feed.models import CollectorState
from job_feed.sync import run_sync
from tests.conftest import NOW, FakeRepo, fixture


def seeded(gh):
    gh.add(FakeRepo("2026-Widgets-New-Grad", fixture("category.md"),
                    description="Collection of 2026 New Grad Jobs in Widgets!"))
    gh.add(FakeRepo("Daily-Visa-Jobs", fixture("h1b.md"), commit_date="2026-12-01T00:00:00Z",
                    description="High quality jobs with visa sponsorship"))
    state = CollectorState(org=gh.org)
    run_sync(state, gh.adapter(), NOW)
    gh.calls.clear()
    return state


def test_unchanged_org_returns_304_and_unchanged_repos_are_not_fetched(gh):
    state = seeded(gh)
    report = run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert gh.calls == ["GET /orgs/example-org/repos"]  # one conditional request, nothing else
    assert not report.fetched and not report.unchanged


def test_pushed_at_change_without_readme_change_skips_the_download(gh):
    state = seeded(gh)
    gh.repos["2026-Widgets-New-Grad"].pushed_at = "2027-01-02T11:30:00Z"  # some other file changed
    report = run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert report.unchanged == ["example-org/2026-Widgets-New-Grad"]
    assert not any("/contents/" in c for c in gh.calls)


def test_readme_content_304_is_a_cache_hit(gh):
    state = seeded(gh)
    repo = state.repos["example-org/2026-Widgets-New-Grad"].model_copy(update={"last_readme_commit_sha": "older"})
    fr = gh.adapter().fetch(repo, force=False)
    assert fr.changed is False and any("/contents/" in c for c in gh.calls)


def test_429_retry_after_is_honoured(gh):
    slept = []
    gh.add(FakeRepo("a", fixture("category.md")))
    gh.scripted = [httpx.Response(429, headers={"Retry-After": "7"})]
    client = gh.client(sleep=slept.append)
    r = client.get("/orgs/example-org/repos")
    assert r.status_code == 200 and slept == [7.0]


def test_403_rate_limit_waits_for_reset_but_bounded(gh):
    slept = []
    gh.add(FakeRepo("a", fixture("category.md")))
    gh.scripted = [httpx.Response(403, text="API rate limit exceeded",
                                  headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "5000"})]
    r = gh.client(sleep=slept.append).get("/orgs/example-org/repos")
    assert r.status_code == 200 and slept == [MAX_WAIT_SECONDS]  # clock is 0: capped, never parked for an hour


def test_403_permission_error_is_not_retried(gh):
    slept = []
    gh.scripted = [httpx.Response(403, text="Resource not accessible by integration")]
    r = gh.client(sleep=slept.append).get("/orgs/example-org/repos")
    assert r.status_code == 403 and slept == []


def test_retries_are_bounded(gh):
    slept = []
    gh.scripted = [httpx.Response(502) for _ in range(10)]
    r = gh.client(sleep=slept.append).get("/orgs/example-org/repos")
    assert r.status_code == 502
    assert slept == [1.0, 2.0, 4.0]  # 3 retries, exponential


def test_low_budget_stops_fetching_and_keeps_old_data(gh):
    state = seeded(gh)
    for r in gh.repos.values():
        r.pushed_at = "2027-01-02T11:00:00Z"
    gh.rate_remaining = 3
    report = run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert len(report.skipped) == 2 and not report.fetched
    assert all(x.is_active_upstream for x in state.listings.values())
