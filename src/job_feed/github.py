"""A small serial GitHub REST client: conditional GETs, pagination and polite rate-limit handling."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

API = "https://api.github.com"
USER_AGENT = "job-feed-collector/0.1"
MAX_RETRIES = 3
MAX_WAIT_SECONDS = 60.0  # never park an Actions job for a whole rate-limit window
LOW_BUDGET = 10


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class GitHubClient:
    """Serial requests only. Honors Retry-After and X-RateLimit-*, with bounded exponential backoff."""

    def __init__(self, token: str | None = None, *, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time,
                 api: str = API, timeout: float = 30.0) -> None:
        headers = {"User-Agent": USER_AGENT, "X-GitHub-Api-Version": "2022-11-28",
                   "Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.api = api.rstrip("/")
        self.http = httpx.Client(headers=headers, transport=transport, timeout=timeout, follow_redirects=True)
        self.sleep, self.clock = sleep, clock
        self.remaining: int | None = None
        self.requests = 0

    @classmethod
    def from_env(cls, **kw: Any) -> GitHubClient:
        return cls(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None, **kw)

    def close(self) -> None:
        self.http.close()

    @property
    def low_budget(self) -> bool:
        return self.remaining is not None and self.remaining < LOW_BUDGET

    def _wait_for(self, r: httpx.Response, attempt: int) -> float | None:
        """Seconds to wait before retrying `r`, or None if it should not be retried."""
        if r.status_code not in (403, 429) and r.status_code < 500:
            return None
        if (ra := r.headers.get("Retry-After")) and ra.strip().isdigit():
            return min(float(ra), MAX_WAIT_SECONDS)
        if r.headers.get("X-RateLimit-Remaining") == "0" and (reset := r.headers.get("X-RateLimit-Reset")):
            try:
                return min(max(float(reset) - self.clock(), 1.0), MAX_WAIT_SECONDS)
            except ValueError:
                pass
        if r.status_code == 403 and "rate limit" not in r.text.lower():
            return None  # a real permission error; retrying will not help
        return float(2 ** attempt)

    def request(self, method: str, url: str, **kw: Any) -> httpx.Response:
        if url.startswith("/"):
            url = self.api + url
        last: httpx.Response | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                self.requests += 1
                r = self.http.request(method, url, **kw)
            except httpx.TransportError as e:
                if attempt == MAX_RETRIES:
                    raise GitHubError(f"{method} {url}: {e}") from e
                self.sleep(float(2 ** attempt))
                continue
            if (rem := r.headers.get("X-RateLimit-Remaining")) and rem.isdigit():
                self.remaining = int(rem)
            wait = self._wait_for(r, attempt)
            if wait is None:
                return r
            last = r
            if attempt < MAX_RETRIES:
                self.sleep(wait)
        assert last is not None
        return last

    def get(self, url: str, *, etag: str | None = None, accept: str | None = None,
            params: dict[str, Any] | None = None) -> httpx.Response:
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if accept:
            headers["Accept"] = accept
        return self.request("GET", url, headers=headers, params=params)

    def get_json(self, url: str, **kw: Any) -> Any:
        r = self.get(url, **kw)
        if r.status_code != 200:
            raise GitHubError(f"GET {url}: HTTP {r.status_code} {r.text[:200]}", r.status_code)
        return r.json()

    def paginate(self, url: str, *, etag: str | None = None,
                 params: dict[str, Any] | None = None) -> tuple[int, list[Any], str | None]:
        """(status, items, etag of page 1). A 304 on page 1 means nothing changed: no items returned."""
        r = self.get(url, etag=etag, params=params)
        if r.status_code == 304:
            return 304, [], etag
        if r.status_code != 200:
            raise GitHubError(f"GET {url}: HTTP {r.status_code} {r.text[:200]}", r.status_code)
        items, first_etag = list(r.json()), r.headers.get("ETag")
        while nxt := _next_link(r.headers.get("Link", "")):
            r = self.get(nxt)
            if r.status_code != 200:
                raise GitHubError(f"GET {nxt}: HTTP {r.status_code}", r.status_code)
            items.extend(r.json())
        return 200, items, first_etag


def _next_link(link: str) -> str | None:
    m = re.search(r'<([^>]+)>;\s*rel="next"', link)
    return m[1] if m else None
