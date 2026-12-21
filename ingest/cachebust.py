"""Stamp every same-site CSS and JS reference in the built site with a content version (?v=...).

Pages and assets are cached separately (assets for hours), so after a deploy a browser could combine a new
script with an old stylesheet, or new and old ES modules, and render a broken board. With the version in every
URL, a changed asset gets a new URL and the browser fetches it with the page that needs it.

The version is a hash of every CSS/JS file being stamped, so it changes whenever any of them does. Covered:
src/href attributes in HTML, and relative ES module specifiers (import ... from "./x.js") in JS. Running it
twice is harmless: references that already carry ?v= are left alone.

Usage: python -m ingest.cachebust public
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

HTML_REF = re.compile(r'''((?:src|href)=")((?:\.{0,2}/)*[\w./-]+\.(?:css|js))(")''')
JS_IMPORT = re.compile(r'''((?:\bfrom|\bimport)\s*\(?\s*")(\.{1,2}/[\w./-]+\.js)(")''')


def version(out: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(out.rglob("*")):
        if f.is_file() and f.suffix in (".css", ".js"):
            h.update(str(f.relative_to(out)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


def stamp(out: Path) -> str:
    v = version(out)
    for f in out.rglob("*.html"):
        text = f.read_text()
        new = HTML_REF.sub(lambda m: f"{m[1]}{m[2]}?v={v}{m[3]}", text)
        if new != text:
            f.write_text(new)
    for f in out.rglob("*.js"):
        text = f.read_text()
        new = JS_IMPORT.sub(lambda m: f"{m[1]}{m[2]}?v={v}{m[3]}", text)
        if new != text:
            f.write_text(new)
    return v


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    out = Path(args[0] if args else "public")
    print(f"stamped {out} with ?v={stamp(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
