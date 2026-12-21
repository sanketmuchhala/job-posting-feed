"""Download each employer's site icon once and commit it as web/assets/logos/{company}.png.

Run by hand when data/company_domains.csv changes:  uv run python scripts/fetch_logos.py [--only slug ...]

Pages then serve logos from this site: no third-party request when someone views a job, and a company without
a verified logo shows its initial instead of a broken image. Sources, in order: Google's public favicon service
(128 px when the site offers it), then DuckDuckGo's. An icon is kept only if it decodes as an image at least
MIN_SIDE pixels on its shortest side; each is normalised to a SIZE x SIZE PNG with transparent padding.
This contacts the two icon services only, never an employer's site or job board.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ingest.seo import LOGOS, slugify  # noqa: E402

DOMAINS = ROOT / "data" / "company_domains.csv"
SIZE = 128
MIN_SIDE = 32
SOURCES = ("https://www.google.com/s2/favicons?domain={d}&sz=128", "https://icons.duckduckgo.com/ip3/{d}.ico")
UA = {"User-Agent": "jobsboard-logo-fetch/1.0"}


def fetch(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
            return r.read() if r.status == 200 else None
    except (urllib.error.URLError, TimeoutError):
        return None  # 404 means the service has no icon for this domain


def best_frame(data: bytes) -> Image.Image | None:
    try:
        img = Image.open(io.BytesIO(data))
        if img.format == "ICO":  # an .ico holds several sizes: take the largest
            img.size = max(img.ico.sizes(), key=lambda s: s[0] * s[1])
        img.load()
    except Exception:  # noqa: BLE001 (any undecodable body is simply not a usable logo)
        return None
    return img.convert("RGBA") if min(img.size) >= MIN_SIDE else None


def normalise(img: Image.Image) -> Image.Image:
    # One resize to SIZE on the long side (down for big icons, up once for small ones), so every logo renders
    # the same way in the browser.
    scale = SIZE / max(img.size)
    img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.paste(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2), img)
    return canvas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="company slugs to refresh")
    args = ap.parse_args(argv)
    LOGOS.mkdir(parents=True, exist_ok=True)
    kept, missing = 0, []
    for row in csv.DictReader(DOMAINS.open()):
        slug, domain = row["company_slug"], row["domain"].strip().lower()
        if args.only and slug not in args.only:
            continue
        img = None
        for src in SOURCES:
            data = fetch(src.format(d=domain))
            img = best_frame(data) if data else None
            if img:
                break
        target = LOGOS / f"{slugify(slug, 80)}.png"
        if img:
            normalise(img).save(target, optimize=True)
            kept += 1
        else:
            target.unlink(missing_ok=True)
            missing.append(f"{slug} ({domain})")
    # The board (web/assets/js/logos.js) reads this list, so it never requests a logo that does not exist.
    (LOGOS / "index.json").write_text(json.dumps(sorted(f.stem for f in LOGOS.glob("*.png"))) + "\n")
    print(f"kept {kept} logos in {LOGOS.relative_to(ROOT)}")
    if missing:
        print("no usable icon (these show the initial):", ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
