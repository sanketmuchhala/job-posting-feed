from datetime import timedelta

from job_feed.models import CollectorState
from job_feed.publisher import build_bundle
from job_feed.sync import run_sync
from tests.conftest import NOW, FakeRepo, fixture

CAT = "example-org/2026-Widgets-New-Grad"
H1B = "example-org/Daily-Visa-Jobs"


def org(gh):
    gh.add(FakeRepo("2026-Widgets-New-Grad", fixture("category.md"),
                    description="Collection of 2026 New Grad Jobs in Widget Engineering!"))
    gh.add(FakeRepo("Daily-Visa-Jobs", fixture("h1b.md"), commit_date="2026-12-01T00:00:00Z",
                    description="High quality jobs with visa sponsorship"))
    gh.add(FakeRepo("2026-Internship", fixture("directory.md"),
                    description="Summary of internship jobs in different industries"))
    gh.add(FakeRepo("data-mover", fixture("unrelated.md"), fork=True, license="GPL-3.0"))
    return CollectorState(org=gh.org)


def touch(gh, name, readme, when="2027-01-02T13:00:00Z"):
    r = gh.repos[name]
    r.readme, r.commit_date, r.pushed_at = readme, when, when


def ids_from(state, repo):
    return {lid for lid, x in state.listings.items() if any(m.repo == repo for m in x.sources)}


def test_first_sync_is_a_baseline_and_classifies_everything(gh):
    state = org(gh)
    report = run_sync(state, gh.adapter(), NOW)
    assert report.baseline_run and not report.failed
    kinds = {r.name: (r.classification, r.health_status) for r in state.repos.values()}
    assert kinds == {
        "2026-Widgets-New-Grad": ("category_5col", "healthy"),
        "Daily-Visa-Jobs": ("h1b_7col", "stale"),  # README last changed > 14 days ago
        "2026-Internship": ("directory", "non_feed"),
        "data-mover": ("unrelated", "non_feed"),
    }
    assert len(state.listings) == 10 + 4
    assert all(x.is_baseline_record for x in state.listings.values())
    assert not ids_from(state, "example-org/2026-Internship") and not ids_from(state, "example-org/data-mover")
    assert state.repos["example-org/data-mover"].reuse_status == "copyleft"
    stale = state.listings["jr:bbbb0000bbbb0000bbbb0001"]
    assert stale.sources[0].source_is_stale and stale.is_active_upstream


def test_dates_inferred_from_readme_commit_time(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    dec29 = state.listings["jr:aaaa0000aaaa0000aaaa0001"]
    assert (dec29.posted_date, dec29.posted_date_precision, dec29.date_inferred) == (
        "2026-12-29", "month_day_inferred", True)
    assert state.listings["jr:aaaa0000aaaa0000aaaa0003"].posted_date == "2027-01-01"


def test_identical_syncs_are_idempotent_and_hash_stable(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    first = build_bundle(state, NOW, baseline_run=True)
    seen = {k: v.first_seen_at for k, v in state.listings.items()}
    later = NOW + timedelta(hours=1)
    run_sync(state, gh.adapter(), later, force=True)  # even a forced re-read changes nothing
    second = build_bundle(state, later, baseline_run=False)
    assert second.manifest.content_hash == first.manifest.content_hash
    assert {k: v.first_seen_at for k, v in state.listings.items()} == seen
    assert len(state.listings) == 14


def test_new_row_after_baseline_is_incremental(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    extra = fixture("category.md").replace(
        "| ↳ | **[Senior Widget",
        "| **[New Co](https://new.example)** | **[Fresh Role](https://jobright.ai/jobs/info/dddd0000dddd0000dddd0001)**"
        " | Waco, TX | Remote | Jan 2 |\n| ↳ | **[Senior Widget", 1)
    touch(gh, "2026-Widgets-New-Grad", extra)
    later = NOW + timedelta(hours=2)
    report = run_sync(state, gh.adapter(), later)
    new = state.listings["jr:dddd0000dddd0000dddd0001"]
    assert report.merge.new_ids == ["jr:dddd0000dddd0000dddd0001"]
    assert not new.is_baseline_record and new.first_seen_at == later


def test_cross_repo_duplicates_merge_into_one_listing(gh):
    state = org(gh)
    shared = fixture("h1b.md").replace("bbbb0000bbbb0000bbbb0003", "aaaa0000aaaa0000aaaa0001")
    touch(gh, "Daily-Visa-Jobs", shared, when="2026-12-01T00:00:00Z")
    run_sync(state, gh.adapter(), NOW)
    lst = state.listings["jr:aaaa0000aaaa0000aaaa0001"]
    assert [m.repo for m in lst.sources] == [CAT, H1B]
    assert lst.sponsorship == "historical"  # only the visa repo knows; category says nothing
    assert lst.work_model == "Hybrid" and lst.level == "Entry"  # each source fills what it knows
    assert len(state.listings) == 13


def test_disappearance_marks_inactive_without_deleting(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    gone = fixture("category.md").replace("aaaa0000aaaa0000aaaa0003", "eeee0000eeee0000eeee0003")
    touch(gh, "2026-Widgets-New-Grad", gone)
    later = NOW + timedelta(hours=3)
    report = run_sync(state, gh.adapter(), later)
    old = state.listings["jr:aaaa0000aaaa0000aaaa0003"]
    assert not old.is_active_upstream and old.removed_from_source_at == later
    assert report.merge.removed_ids == ["jr:aaaa0000aaaa0000aaaa0003"]
    assert not old.sources[0].active_in_source


def test_listing_stays_active_while_any_source_still_has_it(gh):
    state = org(gh)
    shared = fixture("h1b.md").replace("bbbb0000bbbb0000bbbb0003", "aaaa0000aaaa0000aaaa0001")
    touch(gh, "Daily-Visa-Jobs", shared, when="2026-12-01T00:00:00Z")
    run_sync(state, gh.adapter(), NOW)
    moved = fixture("category.md").replace("aaaa0000aaaa0000aaaa0001", "ffff0000ffff0000ffff0001")
    touch(gh, "2026-Widgets-New-Grad", moved)
    run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    lst = state.listings["jr:aaaa0000aaaa0000aaaa0001"]
    assert lst.is_active_upstream
    assert {m.repo: m.active_in_source for m in lst.sources} == {CAT: False, H1B: True}


def test_unrecognized_format_keeps_previous_listings_and_degrades(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    before = ids_from(state, CAT)
    touch(gh, "2026-Widgets-New-Grad", fixture("unsupported.md"))
    report = run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    repo = state.repos[CAT]
    assert report.degraded == [CAT]
    assert repo.health_status == "degraded" and "unsupported" in repo.last_error
    assert repo.classification == "category_5col"  # still known as a feed, waiting for a fix
    assert all(state.listings[i].is_active_upstream for i in before)


def test_unexpected_zero_rows_keeps_previous_listings(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    empty = "# 2026 Widgets\n\n| Company | Job Title | Location | Work Model | Date Posted |\n| - | - | - | - | - |\n"
    touch(gh, "2026-Widgets-New-Grad", empty)
    run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert state.repos[CAT].health_status == "degraded"
    assert "0 valid rows" in state.repos[CAT].last_error
    assert all(x.is_active_upstream for x in state.listings.values())


def test_one_failing_repo_does_not_hurt_the_others(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    gh.failing.add("Daily-Visa-Jobs")
    touch(gh, "Daily-Visa-Jobs", fixture("h1b.md"), when="2027-01-02T13:00:00Z")
    touch(gh, "2026-Widgets-New-Grad", fixture("category.md").replace("Dec 29", "Dec 30"))
    report = run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert list(report.failed) == [H1B] and report.fetched == [CAT]
    assert state.repos[H1B].health_status == "degraded"
    assert all(state.listings[i].is_active_upstream for i in ids_from(state, H1B))
    gh.failing.clear()
    run_sync(state, gh.adapter(), NOW + timedelta(hours=2))
    assert state.repos[H1B].health_status == "healthy" and state.repos[H1B].last_error is None


def test_inactive_listings_are_pruned_after_90_days(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    gone = fixture("category.md").replace("aaaa0000aaaa0000aaaa0003", "eeee0000eeee0000eeee0003")
    touch(gh, "2026-Widgets-New-Grad", gone)
    run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert "jr:aaaa0000aaaa0000aaaa0003" in state.listings
    run_sync(state, gh.adapter(), NOW + timedelta(days=89))
    assert "jr:aaaa0000aaaa0000aaaa0003" in state.listings
    report = run_sync(state, gh.adapter(), NOW + timedelta(days=91))
    assert "jr:aaaa0000aaaa0000aaaa0003" not in state.listings
    assert report.pruned == ["jr:aaaa0000aaaa0000aaaa0003"]
    assert all(x.is_active_upstream for x in state.listings.values() if x.id.startswith("jr:aaaa"))


def test_repo_deleted_from_org_deactivates_its_listings(gh):
    state = org(gh)
    run_sync(state, gh.adapter(), NOW)
    del gh.repos["Daily-Visa-Jobs"]
    run_sync(state, gh.adapter(), NOW + timedelta(hours=1))
    assert H1B not in state.repos
    assert not any(x.is_active_upstream for x in state.listings.values() if x.id.startswith("jr:bbbb"))
