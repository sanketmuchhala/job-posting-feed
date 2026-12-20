"""Fail when a Chrome Origin Trial token in config/webmcp_tokens.json expires within 21 days (or is invalid).

    uv run python scripts/check_origin_trial.py [--days 21] [--file config/webmcp_tokens.json]

A token is base64: 1 version byte, a 64-byte Ed25519 signature, a 4-byte big-endian payload length, then a
JSON payload {"origin", "feature", "expiry" (Unix seconds)}. The signature is Chrome's to check; this only
reads the expiry so the token can be renewed before the page silently loses WebMCP.
"""

from __future__ import annotations

import argparse
import base64
import json
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "config" / "webmcp_tokens.json"
WARN_DAYS = 21


def payload(token: str) -> dict:
    raw = base64.b64decode(token + "=" * (-len(token) % 4), validate=False)
    if len(raw) < 69 or raw[0] not in (2, 3):
        raise ValueError("not an Origin Trial token (bad length or version byte)")
    size = int.from_bytes(raw[65:69], "big")
    body = raw[69:69 + size]
    if len(body) != size:
        raise ValueError("truncated token payload")
    data = json.loads(body)
    if not isinstance(data.get("expiry"), int):
        raise ValueError("token payload has no integer expiry")
    return data


def check(tokens: list[str], now: datetime, days: int = WARN_DAYS) -> list[str]:
    problems = []
    for i, token in enumerate(tokens, 1):
        try:
            p = payload(token)
        except (ValueError, json.JSONDecodeError) as e:
            problems.append(f"token {i}: {e}")
            continue
        expires = datetime.fromtimestamp(p["expiry"], UTC)
        left = (expires - now).total_seconds() / 86400
        label = f"token {i} ({p.get('feature', '?')} for {p.get('origin', '?')})"
        if left < days:
            problems.append(f"{label} expires {expires:%Y-%m-%d} ({left:.0f} days): renew it")
        else:
            print(f"ok: {label} expires {expires:%Y-%m-%d} ({left:.0f} days)")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=WARN_DAYS)
    ap.add_argument("--file", type=Path, default=DEFAULT)
    a = ap.parse_args(argv)
    tokens = json.loads(a.file.read_text()).get("tokens", []) if a.file.is_file() else []
    if not tokens:
        print("no Origin Trial tokens configured (nothing to check)")
        return 0
    problems = check(tokens, datetime.now(UTC), a.days)
    for p in problems:
        print("FAIL", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
