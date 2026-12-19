import json

from job_feed.publisher import build_bundle, canonical_json, sha256, write_bundle
from job_feed.validate import validate_bundle
from tests.test_publisher import T0, state_with


def bundle_dir(tmp_path, n=1200):
    write_bundle(build_bundle(state_with(n), T0, baseline_run=False), tmp_path)
    return tmp_path


def rewrite_shard(tmp_path, mutate):
    """Edit the newest shard and fix its manifest hash, so only the targeted check can fail."""
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    entry = manifest["files"]["job_shards"][0]
    doc = json.loads((tmp_path / entry["name"]).read_text())
    mutate(doc["listings"])
    data = canonical_json(doc)
    (tmp_path / entry["name"]).write_bytes(data)
    entry["sha256"], entry["count"] = sha256(data), len(doc["listings"])
    (tmp_path / "manifest.json").write_bytes(canonical_json(manifest))


def test_clean_bundle_passes(tmp_path):
    assert validate_bundle(bundle_dir(tmp_path)) == []


def test_hash_mismatch_is_caught(tmp_path):
    d = bundle_dir(tmp_path)
    shard = sorted(d.glob("jobs-*.json"))[0]
    shard.write_bytes(shard.read_bytes().replace(b"Role", b"Rule", 1))
    assert any("sha256 does not match" in e for e in validate_bundle(d))


def test_missing_file_and_stray_shard(tmp_path):
    d = bundle_dir(tmp_path)
    (d / "recent.json").unlink()
    (d / "jobs-999-deadbeef.json").write_text('{"listings":[]}')
    errors = validate_bundle(d)
    assert any("recent.json is referenced by the manifest but missing" in e for e in errors)
    assert any("jobs-999-deadbeef.json is not referenced" in e for e in errors)


def test_duplicate_ids_across_shards(tmp_path):
    d = bundle_dir(tmp_path)
    other = json.loads(sorted(d.glob("jobs-*.json"))[0].read_text())["listings"][0]
    rewrite_shard(d, lambda rows: rows.__setitem__(0, other))
    assert any("duplicate listing id" in e for e in validate_bundle(d))


def test_shard_over_the_cap(tmp_path):
    d = bundle_dir(tmp_path, n=1001)
    manifest = json.loads((d / "manifest.json").read_text())
    manifest["files"]["job_shards"][0]["count"] = 1001
    (d / "manifest.json").write_bytes(canonical_json(manifest))
    assert any("exceeds the 1000 shard cap" in e for e in validate_bundle(d))


def test_leaked_readme_jd_and_secrets_are_rejected(tmp_path):
    d = bundle_dir(tmp_path)

    def leak(rows):
        rows[0]["title"] = "x" * 5000  # a pasted job description
        rows[1]["company"] = "ghp_" + "A" * 36  # a token
    rewrite_shard(d, leak)
    (d / "extra.json").write_bytes(canonical_json({"job_description": "...", "resume": {}}))
    errors = validate_bundle(d)
    assert any("5000 chars" in e for e in errors)
    assert any("looks like a secret" in e for e in errors)
    assert any("forbidden field $.job_description" in e for e in errors)
    assert any("forbidden field $.resume" in e for e in errors)


def test_schema_violation_is_reported(tmp_path):
    d = bundle_dir(tmp_path)
    rewrite_shard(d, lambda rows: rows[0].update({"match_score": 91}))
    errors = validate_bundle(d)
    assert any("match_score" in e for e in errors)
