"""Job tables out of README text: GFM pipe tables (with unescaped-pipe repair) and HTML <table> blocks.

Rows are split from the raw lines ourselves, because a GFM parser clamps an over-long row to the
header width and silently drops the trailing cells (often the Date Posted). Cell contents are then
read with markdown-it-py, so links, bold wrappers and entities come out the same way GitHub reads them.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from markdown_it import MarkdownIt

from job_feed.models import MalformedSample, ParseResult, ParserKind, RawRow
from job_feed.normalize import UNKNOWN, split_locations

_MD = MarkdownIt("commonmark").enable("table")

# Header text (normalized) -> canonical column key.
COLUMN_ALIASES = {
    "company": "company", "company name": "company", "employer": "company",
    "job title": "title", "title": "title", "role": "title", "position": "title", "job": "title",
    "location": "location", "locations": "location",
    "work model": "work_model", "work type": "work_model", "workplace": "work_model", "remote": "work_model",
    "date posted": "date", "posted": "date", "date": "date", "posted on": "date",
    "level": "level", "seniority": "level", "experience level": "level",
    "h1b status": "h1b", "h1b": "h1b", "sponsorship": "h1b", "visa sponsorship": "h1b",
    "link": "link", "apply": "link", "application": "link", "url": "link", "apply link": "link",
}
SCHEMAS: dict[str, tuple[str, ...]] = {
    "h1b_7col": ("company", "title", "level", "location", "h1b", "link", "date"),
    "category_5col": ("company", "title", "location", "work_model", "date"),
}
CONTINUATION = {"", "↳", "⤷", "-", "—", "\"", "same", UNKNOWN}
WORK_MODELS = {"remote", "hybrid", "on site", "onsite", "on-site", "in person", "in-person", UNKNOWN, ""}

_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")
_URL = re.compile(r"https?://[^\s)>\]\"']+")
_DATE_CELL = re.compile(
    r"^(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?)$")
_CITY = re.compile(r",\s*[A-Z]{2}\b")
_LINK_COUNT = re.compile(r"\[[^\]]*\]\([^)]+\)|<a\s[^>]*href=", re.I)
_FENCE = re.compile(r"^\s*(```|~~~)")
_HTML_TABLE = re.compile(r"<table\b.*?</table\s*>", re.I | re.S)
MAX_SAMPLES = 5


@dataclass
class Cell:
    text: str
    href: str | None = None
    raw: str = ""
    parts: list[str] = field(default_factory=list)  # set when surplus cells were rejoined


# ----- cells -----

_PROTECTED = re.compile(r"\[[^\[\]\n]*\]\([^()\s]*\)|<a\b[^>]*>.*?</a\s*>", re.I)


def split_row(line: str) -> list[str]:
    """Split one table line on unescaped pipes.

    `\\|` stays inside its cell as a literal pipe, and so does a pipe inside a markdown link's text
    or an <a> tag (`[Acme | Tagline](https://acme.example)` is one company cell).
    """
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    protected = [False] * len(s)
    for m in _PROTECTED.finditer(s):
        for k in range(m.start(), m.end()):
            protected[k] = True
    cells, buf, i = [], [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if s[i] == "|" and not protected[i]:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(s[i])
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _clean(text: str) -> str:
    text = html.unescape(text).replace("\xa0", " ")
    return " ".join(text.split()).strip(" ;")


def parse_cell(raw: str) -> Cell:
    """Plain text and the first link of one markdown cell."""
    href: str | None = None
    texts: list[str] = []
    for tok in (_MD.parseInline(raw)[0].children or []) if raw.strip() else []:
        if tok.type == "link_open" and href is None:
            href = str(tok.attrGet("href") or "") or None
        elif tok.type in ("text", "code_inline"):
            texts.append(tok.content)
        elif tok.type in ("softbreak", "hardbreak"):
            texts.append(" ")
        elif tok.type == "image":
            texts.append(tok.content)
        elif tok.type == "html_inline":
            if href is None and (m := re.search(r"""href\s*=\s*["']([^"']+)""", tok.content, re.I)):
                href = html.unescape(m[1])
            if re.match(r"<br", tok.content, re.I):
                texts.append("; ")
    text = _clean("".join(texts))
    if href is None and (m := _URL.search(text)):
        href = m[0]
    return Cell(text=text, href=href, raw=raw)


def column_key(header_text: str) -> str | None:
    t = re.sub(r"[*_`]", "", header_text).strip().lower()
    t = re.sub(r"\s+", " ", re.sub(r"[^\w\s/-]", " ", t)).strip()
    return COLUMN_ALIASES.get(t)


def detect_schema(keys: list[str | None]) -> ParserKind:
    present = {k for k in keys if k}
    for kind, cols in SCHEMAS.items():
        if set(cols) <= present:
            return kind  # type: ignore[return-value]
    return "none"


# ----- repair -----

def _anchor_ok(key: str, cell: Cell) -> bool:
    t = cell.text.strip()
    if key == "date":
        return t == "" or t.lower() == UNKNOWN or bool(_DATE_CELL.match(t))
    if key == "link":
        return bool(cell.href) or t.lower() in ("", "apply", "link", UNKNOWN)
    if key == "h1b":
        return len(t) <= 40 and not _CITY.search(t) and not cell.href
    if key == "work_model":
        return t.lower() in WORK_MODELS
    return True


def repair_row(cells: list[Cell], keys: list[str | None]) -> tuple[list[Cell], bool] | None:
    """Fit a row to the header width: (cells, rejoined?). None when surplus cells cannot be placed safely.

    Columns left of the elastic column are anchored left, columns right of it are anchored right
    and must look like what they claim to be (a date, a link, a work model, a sponsorship badge).
    The surplus middle is rejoined into the elastic column: Location first, then Job Title.
    """
    m = len(keys)
    while len(cells) > m and not cells[-1].text and not cells[-1].href:
        cells = cells[:-1]
    if len(cells) <= m:
        return cells + [Cell("") for _ in range(m - len(cells))], False
    n = len(cells)
    for elastic in ("location", "title"):
        if elastic not in keys:
            continue
        idx = keys.index(elastic)
        right_keys = keys[idx + 1:]
        right = cells[n - len(right_keys):] if right_keys else []
        if not all(_anchor_ok(k or "", c) for k, c in zip(right_keys, right, strict=True)):
            continue
        middle = cells[idx:n - len(right_keys)]
        parts = [c.text for c in middle if c.text]
        sep = "; " if elastic == "location" else " | "
        merged = Cell(text=sep.join(parts), href=next((c.href for c in middle if c.href), None),
                      raw=" | ".join(c.raw for c in middle), parts=parts)
        return cells[:idx] + [merged] + right, True
    return None


# ----- tables -----

class _HTMLTables(HTMLParser):
    """Rows of (text, first href) cells from one <table> block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[Cell]] = []
        self._row: list[Cell] | None = None
        self._cell: list[str] | None = None
        self._href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._href = [], None
        elif tag == "a" and self._cell is not None and self._href is None:
            self._href = dict(attrs).get("href")
        elif tag == "br" and self._cell is not None:
            self._cell.append("; ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            text = _clean("".join(self._cell))
            self._row.append(Cell(text=text, href=self._href, raw=text))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


class _Builder:
    def __init__(self) -> None:
        self.result = ParseResult()
        self.seen: set[str] = set()

    def malformed(self, line: int, reason: str, text: str) -> None:
        self.result.malformed_row_count += 1
        if len(self.result.malformed_samples) < MAX_SAMPLES:
            self.result.malformed_samples.append(MalformedSample(line=line, reason=reason, text=text[:200]))

    def table(self, header: list[Cell], rows: list[tuple[int, list[Cell], str]], md: bool) -> None:
        res = self.result
        res.tables_seen += 1
        keys = [column_key(c.text) for c in header]
        kind = detect_schema(keys)
        if kind == "none":
            if {"company", "title"} <= {k for k in keys if k}:
                res.unsupported_headers.append(" | ".join(c.text for c in header)[:200])
            return
        res.job_tables += 1
        if res.parser_kind == "none":
            res.parser_kind = kind
        current_company: str | None = None  # carry-forward resets at every table boundary
        current_company_url: str | None = None
        for line_no, cells, raw in rows:
            if not any(c.text or c.href for c in cells):
                continue
            repaired = repair_row(cells, keys)
            if repaired is None:
                self.malformed(line_no, f"{len(cells)} cells for {len(keys)} columns; could not re-anchor", raw)
                continue
            fitted, rejoined = repaired
            res.repaired_row_count += rejoined
            col = {k: c for k, c in zip(keys, fitted, strict=True) if k}
            company = col["company"]
            if company.text.lower() in CONTINUATION and not company.href:
                name, site = current_company or UNKNOWN, current_company_url
            else:
                name, site = company.text, company.href
                current_company, current_company_url = name, site
            title = col["title"]
            link = col.get("link")
            title_text = title.text or UNKNOWN
            posting = (link.href if link else None) or title.href
            if title_text == UNKNOWN and not posting:
                self.malformed(line_no, "missing both job title and URL", raw)
                continue
            loc = col["location"]
            location = loc.text or UNKNOWN
            locations = loc.parts or split_locations(location)
            if loc.parts:
                location = "; ".join(loc.parts)
            key = posting or f"{name}|{title_text}|{location}"
            if key in self.seen:
                res.duplicate_row_count += 1
                continue
            self.seen.add(key)
            h1b = col.get("h1b")
            res.rows.append(RawRow(
                company=name or UNKNOWN, company_url=site, title=title_text, title_url=title.href,
                link_url=link.href if link else None, location=location, locations=locations,
                work_model=(col["work_model"].text if "work_model" in col else "") or UNKNOWN,
                level=(col["level"].text if "level" in col else "") or UNKNOWN,
                sponsorship_raw=h1b.text if h1b is not None else None,
                date_raw=col["date"].text or UNKNOWN, table_index=res.tables_seen - 1, line=line_no))


def parse_readme(text: str) -> ParseResult:
    """Every job table in one README, in document order."""
    b = _Builder()
    b.result.link_count = len(_LINK_COUNT.findall(text))
    html_spans = [(m.start(), m.end()) for m in _HTML_TABLE.finditer(text)]
    tables: list[tuple[int, str, object]] = []  # (offset, kind, payload) so md + html stay in order

    for start, end in html_spans:
        p = _HTMLTables()
        p.feed(text[start:end])
        if p.rows:
            line = text.count("\n", 0, start) + 1
            tables.append((start, "html", (line, p.rows)))

    lines = text.split("\n")
    offsets, pos = [], 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln) + 1
    in_fence, i = False, 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            in_fence = not in_fence
            i += 1
            continue
        inside_html = any(s <= offsets[i] < e for s, e in html_spans)
        if (not in_fence and not inside_html and line.lstrip().startswith("|")
                and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1])):
            header = [parse_cell(c) for c in split_row(line)]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append((j + 1, [parse_cell(c) for c in split_row(lines[j])], lines[j].strip()))
                j += 1
            tables.append((offsets[i], "md", (header, rows)))
            i = j
            continue
        i += 1

    for _, kind, payload in sorted(tables, key=lambda t: t[0]):
        if kind == "md":
            header, rows = payload  # type: ignore[misc]
            b.table(header, rows, md=True)
        else:
            line, html_rows = payload  # type: ignore[misc]
            b.table(html_rows[0], [(line, r, " | ".join(c.text for c in r)) for r in html_rows[1:]], md=False)
    return b.result
