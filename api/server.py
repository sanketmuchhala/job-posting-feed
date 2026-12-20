"""Run the API locally with the standard library's threaded WSGI server.

    DATABASE_URL=sqlite:///data/jobs.db uv run python -m api.server --port 8000
    curl 'http://127.0.0.1:8000/api/jobs?category=ai&work_mode=remote&posted_within=7'

For production run `api.app:app` under any WSGI server (gunicorn, uWSGI, waitress) behind TLS.
"""

from __future__ import annotations

import argparse
import logging
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from api.app import make_app


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class QuietHandler(WSGIRequestHandler):
    def log_message(self, fmt, *args):  # one compact line per request, no client address
        logging.getLogger("api").info("%s", fmt % args)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Serve /api/jobs locally.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--database-url", default=None)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with make_server(args.host, args.port, make_app(args.database_url), server_class=ThreadingWSGIServer,
                     handler_class=QuietHandler) as httpd:
        logging.getLogger("api").info("serving on http://%s:%d/api/jobs", args.host, args.port)
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
