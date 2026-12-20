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
from datetime import UTC, datetime

from api.params import ParamError, parse
from api.query import search
from db.store import DB, DEFAULT_URL, pending_migrations
from ingest.taxonomy import load

log = logging.getLogger("api")


class SchemaNotReady(RuntimeError):
    def __init__(self, missing: list[str]):
        super().__init__(f"{len(missing)} migration(s) pending")
        self.missing = missing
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
    url = database_url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    state = {"schema_ok": False}

    def default_open() -> DB:
        # The API never migrates (production uses a read-only role): run `python -m db.migrate` first.
        db = DB(url)
        if not state["schema_ok"]:
            missing = pending_migrations(db)
            if missing:
                db.close()
                raise SchemaNotReady(missing)
            state["schema_ok"] = True
        return db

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
            if route == "/status":
                db = opener()
                try:
                    ((revision, started, completed, successful, health),) = db.query(
                        "SELECT revision, last_started_at, last_completed_at, last_successful_at, health "
                        "FROM collection_state WHERE id = 1")
                finally:
                    db.close()
                age = ((datetime.now(UTC) - datetime.fromisoformat(successful)).total_seconds()
                       if successful else None)
                return _json(start_response, "200 OK", {
                    "revision": revision, "last_started_at": started, "last_completed_at": completed,
                    "data_updated_at": successful, "health": health, "stale": age is None or age > 43200,
                })
            if route == "/health":
                db = opener()
                try:
                    ((n,),) = db.query("SELECT COUNT(*) FROM jobs WHERE status = 'active'")
                finally:
                    db.close()
                return _json(start_response, "200 OK", {"ok": True, "jobs": n}, cache=0)
            return _json(start_response, "404 Not Found", {"error": "not found"})
        except SchemaNotReady as e:
            log.error("database schema is behind (%s); run python -m db.migrate", ", ".join(e.missing))
            return _json(start_response, "503 Service Unavailable", {"error": "database not migrated"})
        except ParamError as e:
            return _json(start_response, "400 Bad Request", {"error": "invalid parameters", "details": e.errors})
        except Exception:
            log.exception("request failed: %s", path)
            return _json(start_response, "500 Internal Server Error", {"error": "internal error"})

    return app


app = make_app()
