"""The v1 bundle: deterministic JSON, content-hashed 1,000-record shards, and the manifest."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from job_feed.models import (
    CollectorState,
    Counts,
    FileEntry,
    Listing,
    Manifest,
    ManifestFiles,
    RepoRecord,
    SourceExport,
)

SHARD_SIZE = 1000
RECENT_WINDOW = timedelta(days=7)
STATE_FILE = "collector-state.json"
MANIFEST_FILE = "manifest.json"
SOURCES_FILE = "sources.json"
RECENT_FILE = "recent.json"
SHARD_GLOB = "jobs-*.json"


def canonical_json(obj: Any) -> bytes:
    """Sorted keys, no spaces, UTF-8, trailing newline: identical input gives identical bytes."""
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sort_listings(listings: list[Listing]) -> list[Listing]:
    """first_seen_at newest first, then id ascending."""
    return sorted(sorted(listings, key=lambda x: x.id), key=lambda x: x.first_seen_at, reverse=True)


def is_recent(lst: Listing, now: datetime) -> bool:
    """Active and new to us this week. A baseline seed only counts if its posting date is this week,
    so the first sync is not passed off as a flood of brand-new jobs."""
    if not lst.is_active_upstream:
        return False
    if not lst.is_baseline_record:
        return lst.first_seen_at >= now - RECENT_WINDOW
    return bool(lst.posted_date and lst.posted_date >= (now - RECENT_WINDOW).date().isoformat())


def source_export(repo: RepoRecord, active: int) -> dict[str, Any]:
    data = {k: getattr(repo, k) for k in SourceExport.model_fields if k != "active_listings"}
    return SourceExport(**data, active_listings=active).model_dump(mode="json")


def shard_blocks(listings: list[Listing]) -> list[tuple[int, list[Listing]]]:
    """Split newest-first listings into <=1,000-record shards, numbered and filled from the OLDEST end.

    New listings only ever land in the newest (highest-numbered, possibly partial) shard, so older
    shards keep their bytes, names and hashes and are not re-uploaded. Returned newest first, so
    reading the shards in manifest order gives the global first_seen_at DESC, id ASC order.
    """
    oldest_first = listings[::-1]
    blocks = [oldest_first[i:i + SHARD_SIZE][::-1] for i in range(0, len(oldest_first), SHARD_SIZE)]
    return [(n, blocks[n - 1]) for n in range(len(blocks), 0, -1)]


@dataclass
class Bundle:
    files: dict[str, bytes]  # every published asset, collector state and manifest included
    manifest: Manifest

    @property
    def shard_names(self) -> list[str]:
        return [f.name for f in self.manifest.files.job_shards]


def _doc(kind: str, items: list[dict[str, Any]]) -> bytes:
    return canonical_json({"schema_version": "1.0", kind: items})


def build_bundle(state: CollectorState, now: datetime, *, baseline_run: bool) -> Bundle:
    listings = sort_listings(list(state.listings.values()))
    active_by_repo: dict[str, int] = {}
    for lst in listings:
        for m in lst.sources:
            if m.active_in_source:
                active_by_repo[m.repo] = active_by_repo.get(m.repo, 0) + 1
    repos = sorted(state.repos.values(), key=lambda r: r.full_name)
    sources = _doc("sources", [source_export(r, active_by_repo.get(r.full_name, 0)) for r in repos])
    recent_items = [x.model_dump(mode="json") for x in listings if is_recent(x, now)]
    recent = _doc("listings", recent_items)

    files: dict[str, bytes] = {SOURCES_FILE: sources, RECENT_FILE: recent}
    shards: list[FileEntry] = []
    for number, block in shard_blocks(listings):
        data = _doc("listings", [x.model_dump(mode="json") for x in block])
        name = f"jobs-{number:03d}-{sha256(data)[:8]}.json"
        files[name] = data
        shards.append(FileEntry(name=name, sha256=sha256(data), count=len(block)))

    content_hash = sha256("\n".join(
        [f"{SOURCES_FILE}:{sha256(sources)}", f"{RECENT_FILE}:{sha256(recent)}"]
        + [f"{s.name}:{s.sha256}" for s in shards]).encode("utf-8"))
    active = sum(1 for x in listings if x.is_active_upstream)
    counts = Counts(
        total_listings=len(listings), active_listings=active, archived_listings=len(listings) - active,
        recent_7d_listings=len(recent_items), sources_total=len(repos),
        sources_healthy=sum(r.health_status == "healthy" for r in repos),
        sources_stale=sum(r.health_status == "stale" for r in repos),
        sources_degraded=sum(r.health_status in ("degraded", "error") for r in repos),
        sources_non_feed=sum(r.health_status == "non_feed" for r in repos))
    manifest = Manifest(
        generated_at=now, is_baseline_run=baseline_run, content_hash=content_hash, counts=counts,
        files=ManifestFiles(
            sources=FileEntry(name=SOURCES_FILE, sha256=sha256(sources), count=len(repos)),
            recent=FileEntry(name=RECENT_FILE, sha256=sha256(recent), count=len(recent_items)),
            job_shards=shards))
    files[STATE_FILE] = canonical_json(state.model_dump(mode="json"))
    files[MANIFEST_FILE] = canonical_json(manifest.model_dump(mode="json"))
    return Bundle(files=files, manifest=manifest)


def write_bundle(bundle: Bundle, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(SHARD_GLOB):
        if old.name not in bundle.files:
            old.unlink()
    for name, data in bundle.files.items():
        tmp = out_dir / f".{name}.tmp"
        tmp.write_bytes(data)
        tmp.replace(out_dir / name)


def load_state(path: Path) -> CollectorState:
    if not path.exists():
        return CollectorState()
    return CollectorState.model_validate_json(path.read_bytes())


def save_state(state: CollectorState, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(canonical_json(state.model_dump(mode="json")))
    tmp.replace(path)


# ----- reading a bundle back from disk -----

def bundle_from_dir(out_dir: Path) -> Bundle:
    """The bundle `write_bundle` left in `out_dir` (validate it first)."""
    manifest = Manifest.model_validate_json((out_dir / MANIFEST_FILE).read_bytes())
    names = [MANIFEST_FILE, manifest.files.sources.name, manifest.files.recent.name, STATE_FILE,
             *(s.name for s in manifest.files.job_shards)]
    return Bundle(files={n: (out_dir / n).read_bytes() for n in names if (out_dir / n).exists()}, manifest=manifest)


# ----- the rolling GitHub Release -----

RELEASE_TAG = "latest-feed"
UPLOADS = "https://uploads.github.com"
NEXT = ".next"


class PublishError(RuntimeError):
    pass


@dataclass
class PublishResult:
    status: str  # "noop" | "published"
    uploaded: list[str]
    deleted: list[str]


class ReleasePublisher:
    """Publishes a bundle to one rolling release, in an order that never leaves readers stranded.

    1. new content-hashed shards (old ones stay), 2. sources, recent, collector state,
    3. manifest.json LAST, 4. only then delete shards the new manifest no longer names.
    Fixed-name assets are replaced by uploading `<name>.next`, deleting the old asset and renaming,
    because GitHub cannot overwrite an asset in place. A failure before step 3 leaves the previous
    manifest and every shard it names untouched.
    """

    def __init__(self, client, repo: str, tag: str = RELEASE_TAG, uploads: str = UPLOADS) -> None:
        self.client, self.repo, self.tag, self.uploads = client, repo, tag, uploads.rstrip("/")
        self._release: dict[str, Any] | None = None

    # ----- release lookup -----

    def release(self, create: bool = False) -> dict[str, Any] | None:
        if self._release is not None:
            return self._release
        r = self.client.get(f"/repos/{self.repo}/releases/tags/{self.tag}")
        if r.status_code == 200:
            self._release = r.json()
        elif r.status_code == 404 and create:
            r = self.client.request("POST", f"/repos/{self.repo}/releases", json={
                "tag_name": self.tag, "name": "Latest job feed",
                "body": "Rolling v1 job-feed bundle. Read manifest.json first; it is always uploaded last.",
                "make_latest": "false"})
            if r.status_code != 201:
                raise PublishError(f"could not create release {self.tag}: HTTP {r.status_code} {r.text[:200]}")
            self._release = r.json()
            self._release.setdefault("assets", [])
        elif r.status_code != 404:
            raise PublishError(f"release lookup: HTTP {r.status_code} {r.text[:200]}")
        return self._release

    def assets(self) -> dict[str, dict[str, Any]]:
        rel = self.release()
        if rel is None:
            return {}
        r = self.client.get(f"/repos/{self.repo}/releases/{rel['id']}/assets", params={"per_page": 100})
        if r.status_code != 200:
            raise PublishError(f"asset list: HTTP {r.status_code}")
        items = list(r.json())
        page = 2
        while len(items) == 100 * (page - 1):
            more = self.client.get(f"/repos/{self.repo}/releases/{rel['id']}/assets",
                                   params={"per_page": 100, "page": page}).json()
            if not more:
                break
            items.extend(more)
            page += 1
        return {a["name"]: a for a in items}

    def download(self, asset: dict[str, Any]) -> bytes:
        r = self.client.get(f"/repos/{self.repo}/releases/assets/{asset['id']}", accept="application/octet-stream")
        if r.status_code != 200:
            raise PublishError(f"download {asset['name']}: HTTP {r.status_code}")
        return r.content

    def fetch_previous(self) -> tuple[bytes | None, Manifest | None]:
        """(collector-state bytes, manifest) from the release, or (None, None) on the very first run."""
        assets = self.assets()
        state = self.download(assets[STATE_FILE]) if STATE_FILE in assets else None
        manifest = None
        if MANIFEST_FILE in assets:
            manifest = Manifest.model_validate_json(self.download(assets[MANIFEST_FILE]))
        return state, manifest

    # ----- writes -----

    def _upload(self, name: str, data: bytes) -> dict[str, Any]:
        rel = self.release(create=True)
        assert rel is not None
        r = self.client.request("POST", f"{self.uploads}/repos/{self.repo}/releases/{rel['id']}/assets",
                                params={"name": name}, content=data,
                                headers={"Content-Type": "application/json"})
        if r.status_code != 201:
            raise PublishError(f"upload {name}: HTTP {r.status_code} {r.text[:200]}")
        return r.json()

    def _delete(self, asset: dict[str, Any]) -> None:
        r = self.client.request("DELETE", f"/repos/{self.repo}/releases/assets/{asset['id']}")
        if r.status_code not in (204, 404):
            raise PublishError(f"delete {asset['name']}: HTTP {r.status_code}")

    def _rename(self, asset: dict[str, Any], name: str) -> None:
        r = self.client.request("PATCH", f"/repos/{self.repo}/releases/assets/{asset['id']}", json={"name": name})
        if r.status_code != 200:
            raise PublishError(f"rename {asset['name']} -> {name}: HTTP {r.status_code}")

    def _replace(self, name: str, data: bytes, assets: dict[str, dict[str, Any]], log: list[str]) -> None:
        if name not in assets:
            assets[name] = self._upload(name, data)
            log.append(name)
            return
        staged = self._upload(name + NEXT, data)
        self._delete(assets[name])
        self._rename(staged, name)
        assets[name] = {**staged, "name": name}
        log.append(name)

    def publish(self, bundle: Bundle, previous: Manifest | None, *, force: bool = False) -> PublishResult:
        if not force and previous is not None and previous.content_hash == bundle.manifest.content_hash:
            return PublishResult("noop", [], [])
        self.release(create=True)
        assets = self.assets()
        uploaded: list[str] = []
        deleted: list[str] = []
        for name in [n for n in assets if n.endswith(NEXT)]:  # leftovers from an interrupted run
            self._delete(assets.pop(name))
            deleted.append(name)
        for name in bundle.shard_names:  # 1. content-addressed: an existing name already has these bytes
            if name not in assets:
                assets[name] = self._upload(name, bundle.files[name])
                uploaded.append(name)
        for name in (SOURCES_FILE, RECENT_FILE, STATE_FILE):  # 2.
            if name in bundle.files:
                self._replace(name, bundle.files[name], assets, uploaded)
        self._replace(MANIFEST_FILE, bundle.files[MANIFEST_FILE], assets, uploaded)  # 3. LAST
        keep = set(bundle.shard_names)
        for name in sorted(assets):  # 4. only after the manifest points at the new shards
            if name.startswith("jobs-") and name not in keep:
                self._delete(assets[name])
                deleted.append(name)
        return PublishResult("published", uploaded, deleted)

    def pull(self, out_dir: Path) -> tuple[Manifest | None, list[str]]:
        """Mirror the published feed (not the collector state) into out_dir, verifying every hash."""
        assets = self.assets()
        if MANIFEST_FILE not in assets:
            return None, []
        raw = self.download(assets[MANIFEST_FILE])
        manifest = Manifest.model_validate_json(raw)
        out_dir.mkdir(parents=True, exist_ok=True)
        fetched: list[str] = []
        for entry in [manifest.files.sources, manifest.files.recent, *manifest.files.job_shards]:
            path = out_dir / entry.name
            if path.exists() and sha256(path.read_bytes()) == entry.sha256:
                continue
            if entry.name not in assets:
                raise PublishError(f"{entry.name} is named by the manifest but not in the release")
            data = self.download(assets[entry.name])
            if sha256(data) != entry.sha256:
                raise PublishError(f"{entry.name}: downloaded bytes do not match the manifest hash")
            tmp = out_dir / f".{entry.name}.tmp"
            tmp.write_bytes(data)
            tmp.replace(path)
            fetched.append(entry.name)
        keep = {s.name for s in manifest.files.job_shards}
        for old in out_dir.glob(SHARD_GLOB):
            if old.name not in keep:
                old.unlink()
        (out_dir / MANIFEST_FILE).write_bytes(raw)
        return manifest, fetched
