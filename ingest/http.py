"""A polite, anonymous HTTP client.

- No Authorization header, no cookies kept between requests, no proxies, no browser.
- At most 2 requests per second per host (or slower if robots.txt sets a Crawl-delay, or HOST_MIN_INTERVAL
  sets a floor for that host even when its robots.txt cannot be read).
- robots.txt is honoured for every URL; a disallowed URL is never requested.
- 429 and 5xx are retried up to 3 times with exponential backoff (1, 2, 4 s) or Retry-After, capped at 60 s.
- Conditional GET: with conditional=True, the request carries the If-None-Match / If-Modified-Since
  validators remembered for that URL (`validators`, loaded from and saved to the database's http_cache
  table by ingest.run), and an unchanged board answers 304 with no body.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "JobsBoardDev/1.0 (+https://jobsboard.dev/about; open-ats-index)"
MAX_WAIT = 60.0
# Per-host floors (seconds between requests). Lever's robots.txt asks Crawl-delay: 1; this keeps that spacing
# when robots.txt is unreachable or the client was built with a shorter interval.
HOST_MIN_INTERVAL = {"api.lever.co": 1.0, "api.eu.lever.co": 1.0}
RETRIES = 3


class RobotsDisallowed(RuntimeError):
    pass


class PoliteClient:
    def __init__(self, *, transport: httpx.BaseTransport | None = None, min_interval: float = 0.5,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 timeout: float | httpx.Timeout | None = None, respect_robots: bool = True,
                 jitter: float = 0.2, rand: Callable[[], float] = random.random) -> None:
        # Explicit per-phase timeouts: a slow board cannot stall the run.
        timeout = timeout if timeout is not None else httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)
        self._client = httpx.Client(transport=transport, timeout=timeout, follow_redirects=True,
                                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                                    trust_env=False)
        self.min_interval = min_interval
        self.sleep = sleep
        self.clock = clock
        self.respect_robots = respect_robots
        self.jitter = jitter  # up to this fraction of the interval is added at random, so runs never align
        self.rand = rand
        self._last: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self.requests = 0
        self.validators: dict[str, dict[str, str]] = {}  # url -> {"etag": ..., "last_modified": ...}
        self.not_modified = 0

    def close(self) -> None:
        self._client.close()

    # ----- pacing -----
    def _interval(self, host: str) -> float:
        rp = self._robots.get(host)
        delay = rp.crawl_delay(USER_AGENT) if rp else None
        return max(self.min_interval, HOST_MIN_INTERVAL.get(host, 0.0), float(delay or 0))

    def _pace(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            interval = self._interval(host)
            wait = interval * (1 + self.jitter * self.rand()) - (self.clock() - last)
            if wait > 0:
                self.sleep(wait)
        self._last[host] = self.clock()

    # ----- robots.txt -----
    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if host not in self._robots:
            self._robots[host] = self._load_robots(f"{parts.scheme}://{host}/robots.txt", host)
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def _load_robots(self, url: str, host: str) -> RobotFileParser | None:
        rp = RobotFileParser(url)
        try:
            resp = self._send("GET", url, host, accept="text/plain")
        except httpx.HTTPError as exc:
            log.warning("robots.txt unreachable for %s (%s): treating as disallowed", host, exc)
            rp.parse(["User-agent: *", "Disallow: /"])
            return rp
        if resp.status_code >= 500:
            rp.parse(["User-agent: *", "Disallow: /"])
        elif resp.status_code >= 400:
            return None  # no robots.txt: everything allowed
        else:
            rp.parse(resp.text.splitlines())
        return rp

    # ----- requests -----
    def _send(self, method: str, url: str, host: str, *, params: dict | None = None,
              accept: str | None = None, json: dict | None = None,
              extra: dict[str, str] | None = None) -> httpx.Response:
        headers = ({"Accept": accept} if accept else {}) | (extra or {}) or None
        for attempt in range(RETRIES + 1):
            self._pace(host)
            self._client.cookies.clear()
            self.requests += 1
            resp = self._client.request(method, url, params=params, headers=headers, json=json)
            self._client.cookies.clear()
            if resp.status_code != 429 and resp.status_code < 500 or attempt == RETRIES:
                return resp
            wait = (_retry_after(resp) or 2.0 ** attempt) * (1 + self.jitter * self.rand())
            log.info("%s %s -> %s, retrying in %.1fs", method, url, resp.status_code, min(wait, MAX_WAIT))
            self.sleep(min(wait, MAX_WAIT))
        raise AssertionError("unreachable")

    def get(self, url: str, *, params: dict | None = None, accept: str | None = None,
            conditional: bool = False, extra_headers: dict[str, str] | None = None) -> httpx.Response:
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        key = cache_key(url, params)
        extra: dict[str, str] = dict(extra_headers or {})
        if conditional and key in self.validators:
            v = self.validators[key]
            if v.get("etag"):
                extra["If-None-Match"] = v["etag"]
            if v.get("last_modified"):
                extra["If-Modified-Since"] = v["last_modified"]
        resp = self._send("GET", url, urlsplit(url).netloc.lower(), params=params, accept=accept, extra=extra)
        if conditional:
            if resp.status_code == 304:
                self.not_modified += 1
            elif resp.status_code == 200:
                etag, modified = resp.headers.get("ETag"), resp.headers.get("Last-Modified")
                if etag or modified:
                    self.validators[key] = {k: v for k, v in (("etag", etag), ("last_modified", modified)) if v}
                else:
                    self.validators.pop(key, None)
        return resp

    def head(self, url: str) -> httpx.Response:
        """HEAD (link liveness checks). Same robots.txt and pacing rules."""
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        return self._send("HEAD", url, urlsplit(url).netloc.lower(), accept="text/html")

    def forget(self, url: str, params: dict | None = None) -> None:
        """Drop a URL's validators (used when one page cannot stand for the whole board)."""
        self.validators.pop(cache_key(url, params), None)

    def post(self, url: str, *, json: dict) -> httpx.Response:
        """A read-only JSON query sent as POST (Workday's job search). Same robots.txt and pacing rules."""
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        return self._send("POST", url, urlsplit(url).netloc.lower(), json=json)


def cache_key(url: str, params: dict | None = None) -> str:
    if not params:
        return url
    return url + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    try:
        return float(value) if value else None
    except ValueError:
        return None
