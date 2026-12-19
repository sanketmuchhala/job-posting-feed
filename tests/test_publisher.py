import json
from datetime import UTC, datetime, timedelta

import pytest

from job_feed.models import CollectorState, Listing, RepoRecord, SourceMembership
from job_feed.publisher import (
    MANIFEST_FILE,
    SHARD_SIZE,
    STATE_FILE,
    PublishError,
    build_bundle,
    bundle_from_dir,
    write_bundle,
)
from job_feed.validate import validate_bundle
from tests.release_fake import FakeReleases

T0 = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
REPO = "example-org/2026-Widgets-New-Grad"


def listing(i: int, first_seen: datetime) -> Listing:
    return Listing(
        id=f"jr:{i:024x}", id_kind="jobright", jobright_id=f"{i:024x}", company=f"Company {i % 50}",
        title=f"Role {i}", url=f"https://jobright.ai/jobs/info/{i:024x}", first_seen_at=first_seen,
        last_seen_at=first_seen.replace(hour=0, minute=0), sources=[SourceMembership(
            repo=REPO, category="Widgets", role_track="new_grad", repo_url="https://github.com/" + REPO,
            first_seen_in_source_at=first_seen, last_seen_in_source_at=first_seen.replace(hour=0, minute=0))])


def state_with(n: int, start: int = 0) -> CollectorState:
    s = CollectorState(org="example-org")
    s.repos[REPO] = RepoRecord(repo_id=1, full_name=REPO, name="2026-Widgets-New-Grad",
                               html_url="https://github.com/" + REPO, classification="category_5col",
                               parser_kind="category_5col", health_status="healthy")
    for i in range(start, start + n):
        lst = listing(i, T0 - timedelta(minutes=i))
        s.listings[lst.id] = lst
    return s


# ----- bundle -----

@pytest.mark.parametrize("n, shards", [(0, []), (1000, [1000]), (1001, [1, 1000]), (2500, [500, 1000, 1000])])
def test_shards_hold_at_most_1000_and_fill_from_the_oldest_end(n, shards):
    b = build_bundle(state_with(n), T0, baseline_run=False)
    assert [s.count for s in b.manifest.files.job_shards] == shards
    assert all(s.count <= SHARD_SIZE for s in b.manifest.files.job_shards)
    numbers = [s.name.split("-")[1] for s in b.manifest.files.job_shards]
    assert numbers == sorted(numbers, reverse=True)  # newest (highest number) first


def test_bundle_bytes_are_deterministic():
    a = build_bundle(state_with(1500), T0, baseline_run=False)
    b = build_bundle(state_with(1500), T0 + timedelta(minutes=5), baseline_run=False)
    assert a.manifest.content_hash == b.manifest.content_hash
    for name in a.shard_names + ["sources.json", "recent.json"]:
        assert a.files[name] == b.files[name]
    doc = json.loads(a.files[a.shard_names[0]])
    firsts = [x["first_seen_at"] for x in doc["listings"]]
    assert firsts == sorted(firsts, reverse=True)  # first_seen_at DESC within a shard


def test_a_new_listing_only_changes_the_newest_shard():
    s = state_with(2500)
    before = build_bundle(s, T0, baseline_run=False)
    new = listing(99999, T0 + timedelta(hours=1))
    s.listings[new.id] = new
    after = build_bundle(s, T0 + timedelta(hours=1), baseline_run=False)
    assert set(before.shard_names) - set(after.shard_names) == {before.shard_names[0]}
    assert before.shard_names[1:] == after.shard_names[1:]


def test_recent_excludes_baseline_flood_but_keeps_this_weeks_postings():
    s = state_with(3)
    ids = sorted(s.listings)
    s.listings[ids[0]].is_baseline_record = True  # baseline, no posting date: not recent
    s.listings[ids[1]].is_baseline_record = True
    s.listings[ids[1]].posted_date = "2027-01-01"  # baseline but posted this week: recent
    b = build_bundle(s, T0, baseline_run=True)
    recent = {x["id"] for x in json.loads(b.files["recent.json"])["listings"]}
    assert recent == {ids[1], ids[2]}
    assert b.manifest.is_baseline_run and b.manifest.counts.recent_7d_listings == 2


# ----- release publishing -----

def published(fake, state, now, prev=None, force=False):
    b = build_bundle(state, now, baseline_run=False)
    return b, fake.publisher().publish(b, prev, force=force)


def test_first_publish_creates_the_release_and_uploads_manifest_last():
    fake = FakeReleases()
    b, res = published(fake, state_with(1500), T0)
    uploads = [e[1] for e in fake.log if e[0] == "upload"]
    assert fake.log[0] == ("create",)
    assert uploads[:2] == b.shard_names  # shards first
    assert uploads[-1] == MANIFEST_FILE  # manifest last
    assert set(fake.by_name()) == set(b.files)
    assert res.status == "published"


def test_update_replaces_manifest_last_and_prunes_old_shards_after():
    fake = FakeReleases()
    s = state_with(1500)
    first, _ = published(fake, s, T0)
    new = listing(99999, T0 + timedelta(hours=1))
    s.listings[new.id] = new
    fake.log.clear()
    second, res = published(fake, s, T0 + timedelta(hours=1), prev=first.manifest)
    ops = fake.log
    manifest_live = ops.index(("rename", MANIFEST_FILE + ".next", MANIFEST_FILE))
    old_shard = first.shard_names[0]
    assert ops.index(("upload", second.shard_names[0])) < manifest_live  # new shard before manifest
    assert ops.index(("delete", old_shard)) > manifest_live  # old shard pruned only afterwards
    assert ("upload", first.shard_names[1]) not in ops  # unchanged shard not re-uploaded
    assert res.deleted == [old_shard]
    assert fake.by_name()[MANIFEST_FILE] == second.files[MANIFEST_FILE]
    assert not any(n.endswith(".next") for n in fake.by_name())


def test_unchanged_content_is_a_noop_with_no_requests():
    fake = FakeReleases()
    s = state_with(10)
    first, _ = published(fake, s, T0)
    fake.log.clear()
    _, res = published(fake, s, T0 + timedelta(hours=1), prev=first.manifest)
    assert res.status == "noop" and fake.log == []
    _, forced = published(fake, s, T0 + timedelta(hours=1), prev=first.manifest, force=True)
    assert forced.status == "published"


def test_failure_before_the_manifest_leaves_the_old_feed_readable():
    fake = FakeReleases()
    s = state_with(1500)
    first, _ = published(fake, s, T0)
    new = listing(99999, T0 + timedelta(hours=1))
    s.listings[new.id] = new
    fake.fail_upload.add("recent.json.next")
    with pytest.raises(PublishError):
        published(fake, s, T0 + timedelta(hours=1), prev=first.manifest)
    live = fake.by_name()
    assert live[MANIFEST_FILE] == first.files[MANIFEST_FILE]
    assert all(live.get(n) == first.files[n] for n in first.shard_names)  # every shard it names is intact


def test_fetch_previous_and_pull_roundtrip(tmp_path):
    fake = FakeReleases()
    pub = fake.publisher()
    assert pub.fetch_previous() == (None, None)  # first ever run
    first, _ = published(fake, state_with(1200), T0)
    state, manifest = fake.publisher().fetch_previous()
    assert state == first.files[STATE_FILE] and manifest.content_hash == first.manifest.content_hash
    m, fetched = fake.publisher().pull(tmp_path)
    assert m.content_hash == first.manifest.content_hash
    assert not (tmp_path / STATE_FILE).exists()  # collector state is never mirrored
    assert len(fetched) == 4  # sources, recent, 2 shards
    assert fake.publisher().pull(tmp_path)[1] == []  # already current: nothing downloaded


def test_written_bundle_validates_and_reloads(tmp_path):
    b = build_bundle(state_with(1200), T0, baseline_run=True)
    write_bundle(b, tmp_path)
    assert validate_bundle(tmp_path) == []
    assert bundle_from_dir(tmp_path).files == b.files
