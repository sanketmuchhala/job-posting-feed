"""Comparison chart from benchmark/results/latest.json: median tokens an agent spends per usable job, per source.

    uv run python benchmark/render_chart.py [--results benchmark/results/latest.json] [--out benchmark/results]

Writes token-cost.svg (and token-cost.png when rsvg-convert is installed). Sources that could not be measured
(robots.txt disallows them, auth or payment walls, not configured) are listed with their status instead of a bar,
so nothing is drawn from data that was not collected.
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
INK, INK2, GRID, BAR, SURFACE = "#191919", "#666666", "#e6e6e6", "#257de0", "#ffffff"
FONT = "Geist, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def chart(doc: dict) -> str:
    rows = doc["summary"]
    measured = sorted([r for r in rows if r.get("tokens_per_job")], key=lambda r: r["tokens_per_job"])
    other = [r for r in rows if not r.get("tokens_per_job")]
    w, left, right, top, row = 860, 200, 150, 84, 30
    h = top + (len(measured) + len(other)) * row + 60
    hi = max([r["tokens_per_job"] for r in measured] + [1])
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
           f'aria-labelledby="t d" font-family="{esc(FONT)}">',
           '<title id="t">Tokens an agent spends per usable job, by source</title>',
           f'<desc id="d">Median over the benchmark queries; tokenizer {esc(doc.get("tokenizer"))}; '
           f'generated {esc(doc.get("generated_at"))}. Lower is cheaper.</desc>',
           f'<rect width="{w}" height="{h}" fill="{SURFACE}"/>',
           f'<text x="24" y="32" font-size="16" font-weight="600" fill="{INK}">'
           'Tokens per usable job, by source</text>',
           f'<text x="24" y="52" font-size="12" fill="{INK2}">Median over '
           f'{len(doc.get("runs", [])) // max(1, len(rows))}'
           f' queries · tokenizer {esc(doc.get("tokenizer"))} · logged out · {esc(doc.get("generated_at"))}</text>']
    span = w - left - right
    for i, r in enumerate(measured):
        y = top + i * row
        bw = max(2.0, span * r["tokens_per_job"] / hi)
        rad = min(4, bw / 2)
        out.append(f'<text x="{left - 10}" y="{y + 15}" font-size="12" fill="{INK}" text-anchor="end">'
                   f'{esc(r["target"])}</text>')
        out.append(f'<path d="M{left},{y + 3} h{bw - rad:.1f} a{rad},{rad} 0 0 1 {rad},{rad} v{16 - 2 * rad} '
                   f'a{rad},{rad} 0 0 1 -{rad},{rad} h-{bw - rad:.1f} z" fill="{BAR}"><title>{esc(r["target"])}: '
                   f'{r["tokens_per_job"]:,.0f} tokens per job, {r["median_kb"]} KB median payload, extraction '
                   f'{r["mean_extraction_success"]:.0%}</title></path>')
        out.append(f'<text x="{left + bw + 8:.1f}" y="{y + 15}" font-size="11" fill="{INK2}">'
                   f'{r["tokens_per_job"]:,.0f} tok/job · {r["median_kb"]} KB</text>')
    for j, r in enumerate(other):
        y = top + (len(measured) + j) * row
        status = ", ".join(f"{k} ×{v}" for k, v in r["statuses"].items())
        out.append(f'<text x="{left - 10}" y="{y + 15}" font-size="12" fill="{INK}" text-anchor="end">'
                   f'{esc(r["target"])}</text>')
        out.append(f'<text x="{left}" y="{y + 15}" font-size="11" fill="{INK2}">not measured: {esc(status)}</text>')
    out.append(f'<text x="24" y="{h - 20}" font-size="11" fill="{INK2}">Aggregate numbers only; no third-party '
               'content is stored or redistributed.</text>')
    return "\n".join(out) + "\n</svg>\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", type=Path, default=HERE / "results" / "latest.json")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args(argv)
    svg = a.out / "token-cost.svg"
    svg.write_text(chart(json.loads(a.results.read_text())))
    exe = shutil.which("rsvg-convert")
    if exe:
        subprocess.run([exe, "-o", str(a.out / "token-cost.png"), str(svg)], check=True)
    print(svg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
