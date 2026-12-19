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
