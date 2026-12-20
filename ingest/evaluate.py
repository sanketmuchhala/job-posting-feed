"""Evaluate the classifier on a labelled title benchmark.

    uv run python -m ingest.evaluate tests/fixtures/benchmark_proposed.yml [--json]

Scoring rules (fixed; never tuned to the classifier):
* Every title is in the denominator. An `uncategorized` result counts as wrong.
* A CS title is category-correct when the predicted category equals the expected one,
  and exact-correct when the subcategory matches too.
* A non-CS title (expected_category null) is correct only when the result is `non_cs`.
  A CS label on it is a non-CS false positive; `uncategorized` is wrong but not a false positive.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from ingest.classify import CLASSIFIED, NON_CS, UNCATEGORIZED, classify


def load_benchmark(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or not isinstance(data.get("titles"), list):
        raise ValueError(f"{path}: expected a mapping with a 'titles' list")
    return data


def evaluate(items: list[dict]) -> dict:
    total = len(items)
    cat_ok = exact_ok = 0
    statuses: Counter = Counter()
    per_cat = defaultdict(lambda: {"total": 0, "correct": 0})
    misses, false_pos = [], []
    for it in items:
        want_cat, want_sub = it.get("expected_category"), it.get("expected_subcategory")
        r = classify(it["title"])
        statuses[r.classification_status] += 1
        key = want_cat or "non_cs"
        per_cat[key]["total"] += 1
        if want_cat is None:
            ok = r.classification_status == NON_CS
            exact = ok
            if r.classification_status == CLASSIFIED:
                false_pos.append({"title": it["title"], "predicted": r.subcategory})
        else:
            ok = r.classification_status == CLASSIFIED and r.category == want_cat
            exact = ok and r.subcategory == want_sub
        cat_ok += ok
        exact_ok += exact
        per_cat[key]["correct"] += ok
        if not exact:
            misses.append({
                "title": it["title"],
                "expected": f"{want_cat}/{want_sub}" if want_cat else "non_cs",
                "got": f"{r.category}/{r.subcategory}" if r.category else r.classification_status,
                "confidence": r.confidence,
                "category_correct": bool(ok),
                "reasons": r.reasons,
            })
    covered = statuses[CLASSIFIED] + statuses[NON_CS]
    return {
        "total": total,
        "category_correct": cat_ok,
        "exact_correct": exact_ok,
        "category_accuracy": round(cat_ok / total, 4) if total else 0.0,
        "exact_accuracy": round(exact_ok / total, 4) if total else 0.0,
        "coverage": round(covered / total, 4) if total else 0.0,
        "uncategorized_rate": round(statuses[UNCATEGORIZED] / total, 4) if total else 0.0,
        "statuses": dict(statuses),
        "per_category": {k: dict(v) for k, v in sorted(per_cat.items())},
        "non_cs_false_positives": false_pos,
        "misclassifications": misses,
    }


def _print(report: dict, meta: dict) -> None:
    print(f"benchmark: {meta.get('path')}  status: {meta.get('status', 'n/a')}")
    print(f"category accuracy: {report['category_correct']}/{report['total']} ({report['category_accuracy']:.0%})")
    print(f"exact (category+subcategory): {report['exact_correct']}/{report['total']} ({report['exact_accuracy']:.0%})")
    cov, unc = report["coverage"], report["uncategorized_rate"]
    print(f"coverage: {cov:.0%}  uncategorized: {unc:.0%}  {report['statuses']}")
    print("per category:")
    for k, v in report["per_category"].items():
        print(f"  {k:24} {v['correct']}/{v['total']}")
    print(f"non-CS false positives: {len(report['non_cs_false_positives'])}")
    for fp in report["non_cs_false_positives"]:
        print(f"  {fp['title']!r} -> {fp['predicted']}")
    print("misses (exact):")
    for m in report["misclassifications"]:
        flag = "sub" if m["category_correct"] else "CAT"
        print(f"  [{flag}] {m['title']!r}: expected {m['expected']}, got {m['got']} ({m['confidence']})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("benchmark")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args(argv)
    data = load_benchmark(args.benchmark)
    report = evaluate(data["titles"])
    if args.json:
        print(json.dumps({"benchmark": args.benchmark, "status": data.get("status"), **report}, indent=2))
    else:
        _print(report, {"path": args.benchmark, "status": data.get("status")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
