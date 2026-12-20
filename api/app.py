"""WSGI application (standard library only).

  GET /api/jobs            search, filter, sort, paginate, facets (see api/params.py)
  GET /jobboard/api/jobs   the same, for a reverse proxy that serves the board under /jobboard/
  GET /api/taxonomy        categories and subcategories with labels (for filter UIs)
  GET /api/health          {"ok": true, "jobs": <active jobs>}

Read-only. Every response is JSON with nosniff and a short public cache. CORS allows GET from anywhere
because the data is public; no cookies or credentials are read or set.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable

from api.params import ParamError, parse
from api.query import search
from db.store import DB, DEFAULT_URL, connect
from ingest.taxonomy import load

log = logging.getLogger("api")
PREFIXES = ("/api", "/jobboard/api")


def _json(start_response: Callable, status: str, body: dict, cache: int = 60) -> Iterable[bytes]:
    data = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(data))),
        ("X-Content-Type-Options", "nosniff"),
        ("Cache-Control", f"public, max-age={cache}" if status.startswith("200") else "no-store"),
        ("Access-Control-Allow-Origin", "*"),
        ("Access-Control-Allow-Methods", "GET, OPTIONS"),
        ("Referrer-Policy", "no-referrer"),
    ])
    return [data]


def _taxonomy() -> dict:
    tax = load()
    return {"version": tax.version, "categories": [
        {"slug": c.slug, "label": c.label,
         "subcategories": [{"slug": s, "label": tax.subcategories[s].label} for s in c.subcategories]}
        for c in tax.categories.values()]}


def make_app(database_url: str | None = None, open_db: Callable[[], DB] | None = None):
    url = database_url or os.environ.get("DATABASE_URL")
    state = {"migrated": False}

    def default_open() -> DB:
        if not state["migrated"]:  # migrate once per process, not on every request
            connect(url).close()
            state["migrated"] = True
        return DB(url or DEFAULT_URL)

    opener = open_db or default_open

    def app(environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "") or "/"
        route = next((path[len(p):] for p in PREFIXES if path == p or path.startswith(p + "/")), None)
        if route is None:
            return _json(start_response, "404 Not Found", {"error": "not found"})
        if method == "OPTIONS":
            return _json(start_response, "200 OK", {}, cache=600)
        if method not in ("GET", "HEAD"):
            return _json(start_response, "405 Method Not Allowed", {"error": "GET only"})
        try:
            if route == "/taxonomy":
                return _json(start_response, "200 OK", _taxonomy(), cache=3600)
            if route in ("/jobs", "/jobs/"):
                params = parse(environ.get("QUERY_STRING", ""))
                db = opener()
                try:
                    body = search(db, params)
                finally:
                    db.close()
                return _json(start_response, "200 OK", body)
            if route == "/health":
                db = opener()
                try:
                    ((n,),) = db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")
                finally:
                    db.close()
                return _json(start_response, "200 OK", {"ok": True, "jobs": n}, cache=0)
            return _json(start_response, "404 Not Found", {"error": "not found"})
        except ParamError as e:
            return _json(start_response, "400 Bad Request", {"error": "invalid parameters", "details": e.errors})
        except Exception:
            log.exception("request failed: %s", path)
            return _json(start_response, "500 Internal Server Error", {"error": "internal error"})

    return app


app = make_app()
