"""Pre-publish checks: bundle integrity, schema, and a privacy/hygiene scan. Any error blocks the upload."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from job_feed.models import Listing, Manifest, SourceExport
from job_feed.publisher import MANIFEST_FILE, SHARD_GLOB, SHARD_SIZE, sha256

FORBIDDEN_KEYS = {
    "readme", "readme_text", "raw_readme", "readme_content", "content", "body", "html",
    "description_full", "full_description", "job_description", "jd", "jd_text", "description_html",
    "resume", "resume_text", "resume_json", "score", "match_score", "fit_score", "quality_score",
    "token", "access_token", "api_key", "apikey", "secret", "password", "authorization", "cookie",
}
MAX_STRING = 2000  # anything longer is a pasted README or job description, not a feed field
SECRETS = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-(?:ant-|or-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}"),
]


def _walk(obj: Any, path: str = "$") -> Iterator[tuple[str, str | None, Any]]:
    """(path, key, value) for every value in a JSON document."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}.{k}", k, v
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield f"{path}[{i}]", None, v
            yield from _walk(v, f"{path}[{i}]")


def privacy_errors(name: str, doc: Any) -> list[str]:
    errors: list[str] = []
    for path, key, value in _walk(doc):
        if key is not None and key.lower() in FORBIDDEN_KEYS:
            errors.append(f"{name}: forbidden field {path}")
        if isinstance(value, str):
            if len(value) > MAX_STRING:
                errors.append(f"{name}: {path} is {len(value)} chars (raw README or job description?)")
            if any(p.search(value) for p in SECRETS):
                errors.append(f"{name}: {path} looks like a secret or token")
        if len(errors) >= 20:
            break
    return errors


def _load(path: Path) -> tuple[bytes, Any]:
    data = path.read_bytes()
    return data, json.loads(data)


def validate_bundle(out_dir: Path) -> list[str]:
    """Every problem found; an empty list means the bundle may be published."""
    errors: list[str] = []
    mpath = out_dir / MANIFEST_FILE
    if not mpath.exists():
        return [f"{MANIFEST_FILE} is missing"]
    try:
        manifest = Manifest.model_validate_json(mpath.read_bytes())
    except ValidationError as e:
        return [f"{MANIFEST_FILE}: {e}"]

    def check(entry, kind: str, model) -> list[dict[str, Any]]:
        p = out_dir / entry.name
        if not p.exists():
            errors.append(f"{entry.name} is referenced by the manifest but missing")
            return []
        data, doc = _load(p)
        if sha256(data) != entry.sha256:
            errors.append(f"{entry.name}: sha256 does not match the manifest")
        items = doc.get(kind) if isinstance(doc, dict) else None
        if not isinstance(items, list):
            errors.append(f"{entry.name}: no '{kind}' list")
            return []
        if len(items) != entry.count:
            errors.append(f"{entry.name}: {len(items)} records, manifest says {entry.count}")
        for i, item in enumerate(items):
            try:
                model.model_validate(item)
            except ValidationError as e:
                errors.append(f"{entry.name}[{i}]: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
                break
        errors.extend(privacy_errors(entry.name, doc))
        return items

    check(manifest.files.sources, "sources", SourceExport)
    check(manifest.files.recent, "listings", Listing)
    seen: set[str] = set()
    total = 0
    for entry in manifest.files.job_shards:
        if entry.count > SHARD_SIZE:
            errors.append(f"{entry.name}: {entry.count} records exceeds the {SHARD_SIZE} shard cap")
        for item in check(entry, "listings", Listing):
            lid = item.get("id")
            if lid in seen:
                errors.append(f"duplicate listing id {lid} across shards")
            seen.add(lid)
            total += 1
    if total != manifest.counts.total_listings:
        errors.append(f"shards hold {total} listings, manifest counts {manifest.counts.total_listings}")
    listed = {e.name for e in manifest.files.job_shards}
    for stray in sorted(p.name for p in out_dir.glob(SHARD_GLOB)):
        if stray not in listed:
            errors.append(f"{stray} is not referenced by the manifest")
    for extra in sorted(out_dir.glob("*.json")):
        if extra.name.startswith("jobs-") or extra.name in (MANIFEST_FILE, manifest.files.sources.name,
                                                            manifest.files.recent.name):
            continue
        errors.extend(privacy_errors(extra.name, _load(extra)[1]))
    return errors
