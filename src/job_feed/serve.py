"""`job-feed serve`: the dashboard pages plus the published bundle, on 127.0.0.1 only.

Only the public parts of a bundle are served (manifest, sources, recent, job shards). The collector
state never leaves the machine through here.
"""

from __future__ import annotations

import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from job_feed.publisher import MANIFEST_FILE, RECENT_FILE, SOURCES_FILE

WEB = Path(__file__).parent / "web"
DATA_FILES = re.compile(rf"^(?:{re.escape(MANIFEST_FILE)}|{re.escape(SOURCES_FILE)}|{re.escape(RECENT_FILE)}"
                        r"|jobs-\d{3}-[0-9a-f]{8}\.json)$")


class DashboardHandler(SimpleHTTPRequestHandler):
    out_dir: Path = Path("out")

    def __init__(self, *args, out_dir: Path, **kwargs) -> None:
        self.out_dir = out_dir
        super().__init__(*args, directory=str(WEB), **kwargs)

    def translate_path(self, path: str) -> str:
        p = unquote(urlsplit(path).path)
        if p.startswith("/data/"):
            name = p[len("/data/"):]
            if DATA_FILES.match(name):
                return str(self.out_dir / name)
            return str(WEB / "__not_found__")
        return super().translate_path(path)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # quiet: one line per error only
        if args and str(args[1]).startswith(("4", "5")) and "/data/" not in str(args[0]):
            super().log_message(format, *args)


def make_server(out_dir: Path, port: int, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), partial(DashboardHandler, out_dir=out_dir.resolve()))
