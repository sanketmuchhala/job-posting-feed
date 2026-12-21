"""data/companies.csv: the roster of employer boards, one row per board.

Columns (in this order):
  company_slug   unique key of the row: lowercase letters, digits and hyphens
  company_name   display name
  ats_provider   one of PROVIDERS
  board_token    the board's name on that ATS; Workday: "{tenant}/{wdN}/{site}"
  tier           A (polled every run) or B (polled on its shard: hourly runs cover B every 4 hours)
  sector         one of SECTORS
  careers_url    the public board page (derived from provider + token when left empty)
  notes          free text (provenance, verification date)

The pipeline reads this file (ingest.config.load_companies). Rows for a provider that is disabled in
ingest/sources.py are kept but not fetched.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from ingest.base import Company

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "data" / "companies.csv"
PROVIDERS = ("greenhouse", "ashby", "lever", "recruitee", "pinpoint", "workday", "smartrecruiters", "hn_whoishiring")
SECTORS = ("ai-infra", "cybersecurity", "fintech", "devtools", "enterprise-saas", "consumer", "cloud-data", "other")
TIERS = ("A", "B")
B_SHARDS = 4  # tier B: a board is due when utc_hour % 4 == its shard
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
TOKEN = {
    "greenhouse": re.compile(r"^[A-Za-z0-9_-]{1,80}$"),
    "ashby": re.compile(r"^[A-Za-z0-9_. %-]{1,80}$"),
    "lever": re.compile(r"^(?:eu/)?[A-Za-z0-9_-]{1,80}$"),  # "eu/{slug}": an EU-hosted site (api.eu.lever.co)
    "recruitee": re.compile(r"^[a-z0-9-]{1,63}$"),
    "pinpoint": re.compile(r"^[a-z0-9-]{1,63}$"),
    "smartrecruiters": re.compile(r"^[A-Za-z0-9_-]{1,80}$"),
    "workday": re.compile(r"^[a-z0-9_-]{1,63}/wd\d{1,3}/[A-Za-z0-9_-]{1,100}$"),
    "hn_whoishiring": re.compile(r"^whoishiring$"),
}


@dataclass
class Row:
    company_slug: str
    company_name: str
    ats_provider: str
    board_token: str
    tier: str = "B"
    sector: str = "other"
    careers_url: str = ""
    notes: str = ""


FIELDS = [f.name for f in fields(Row)]


def careers_url(provider: str, token: str) -> str:
    if provider == "greenhouse":
        return f"https://job-boards.greenhouse.io/{token}"
    if provider == "ashby":
        return f"https://jobs.ashbyhq.com/{token}"
    if provider == "lever":
        return f"https://jobs.eu.lever.co/{token[3:]}" if token.startswith("eu/") else f"https://jobs.lever.co/{token}"
    if provider == "recruitee":
        return f"https://{token}.recruitee.com/"
    if provider == "pinpoint":
        return f"https://{token}.pinpointhq.com/"
    if provider == "smartrecruiters":
        return f"https://careers.smartrecruiters.com/{token}"
    if provider == "workday":
        tenant, wd, site = token.split("/", 2)
        return f"https://{tenant}.{wd}.myworkdayjobs.com/{site}"
    if provider == "hn_whoishiring":
        return "https://news.ycombinator.com/submitted?id=whoishiring"
    return ""


def read(path: Path = DEFAULT_CSV) -> list[Row]:
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"{path}: header must be {','.join(FIELDS)}; got {','.join(reader.fieldnames or [])}")
        return [Row(**{k: (v or "").strip() for k, v in r.items()}) for r in reader]


def dumps(rows: list[Row]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    for r in sorted(rows, key=lambda r: r.company_slug):
        w.writerow(asdict(r))
    return out.getvalue()


def write(rows: list[Row], path: Path = DEFAULT_CSV) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(rows))


def validate(rows: list[Row]) -> list[str]:
    """Format errors; empty when the roster is valid. Never touches the network."""
    errors: list[str] = []
    seen_slug: dict[str, int] = {}
    seen_board: dict[tuple[str, str], int] = {}
    for n, r in enumerate(rows, start=2):  # line numbers: header is line 1
        where = f"line {n} ({r.company_slug or '?'})"
        if not SLUG.match(r.company_slug):
            errors.append(f"{where}: company_slug must be lowercase letters, digits, hyphens")
        if not r.company_name:
            errors.append(f"{where}: company_name is empty")
        if r.ats_provider not in PROVIDERS:
            errors.append(f"{where}: ats_provider '{r.ats_provider}' is not one of {', '.join(PROVIDERS)}")
        elif not TOKEN[r.ats_provider].match(r.board_token):
            errors.append(f"{where}: board_token '{r.board_token}' is not a valid {r.ats_provider} token")
        if r.tier not in TIERS:
            errors.append(f"{where}: tier must be A or B")
        if r.sector not in SECTORS:
            errors.append(f"{where}: sector '{r.sector}' is not one of {', '.join(SECTORS)}")
        if r.careers_url and not r.careers_url.startswith("https://"):
            errors.append(f"{where}: careers_url must be https")
        if r.company_slug in seen_slug:
            errors.append(f"{where}: duplicate company_slug (also line {seen_slug[r.company_slug]})")
        seen_slug.setdefault(r.company_slug, n)
        board = (r.ats_provider, r.board_token.lower())
        if board in seen_board:
            errors.append(f"{where}: duplicate board {r.ats_provider}/{r.board_token} (also line {seen_board[board]})")
        seen_board.setdefault(board, n)
    return errors


def to_company(r: Row) -> Company:
    slug, board = r.board_token, ""
    if r.ats_provider == "workday":
        tenant, wd, site = r.board_token.split("/", 2)
        slug, board = tenant, f"{wd}/{site}"
    if r.ats_provider == "lever" and r.board_token.startswith("eu/"):
        slug, board = r.board_token[3:], "eu"
    return Company(ats=r.ats_provider, slug=slug, name=r.company_name, industry=r.sector, board=board,
                   tier=r.tier, sector=r.sector, key=r.company_slug)


def to_row(c: Company, notes: str = "") -> Row:
    token = f"{c.slug}/{c.board}" if c.ats == "workday" else f"eu/{c.slug}" if c.ats == "lever" and c.board == "eu" \
        else c.slug
    return Row(company_slug=slugify(c.name), company_name=c.name, ats_provider=c.ats, board_token=token,
               tier=c.tier, sector=c.sector, careers_url=careers_url(c.ats, token), notes=notes)


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:63] or "company"


def shard(c: Company) -> int:
    return int(hashlib.sha256(f"{c.ats}:{c.slug}".encode()).hexdigest(), 16) % B_SHARDS


def due(companies: list[Company], utc_hour: int | None) -> list[Company]:
    """Tier A always; tier B only on its shard. utc_hour=None selects every board (full run)."""
    if utc_hour is None:
        return list(companies)
    return [c for c in companies if c.tier != "B" or shard(c) == utc_hour % B_SHARDS]


# Sector from free-text industry: first matching rule wins (order matters: "AI security" is cybersecurity
# only if no AI rule matched first, which is intended: the AI wave is what this board tracks).
SECTOR_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("ai-infra", re.compile(r"\b(ai|a\.i\.|artificial intelligence|machine learning|ml|llm|gpu|"
                            r"chips?|semiconductors?|robotics|autonomous)\b", re.I)),
    ("cybersecurity", re.compile(r"\b(security|cyber\w*|identity|fraud prevention|privacy)\b", re.I)),
    ("fintech", re.compile(r"\b(fin(ancial)?|fintech|payments?|bank\w*|crypto\w*|trading|lending|credit|"
                           r"insurtech|brokerage|wealth|accounting)\b", re.I)),
    ("devtools", re.compile(r"\b(developer|devtools?|devops|observability|monitoring|code|ci/cd|api platform|"
                            r"open source)\b", re.I)),
    ("cloud-data", re.compile(r"\b(data|databases?|cloud|storage|analytics|infrastructure|networking|cdn|"
                              r"compute|hosting)\b", re.I)),
    ("consumer", re.compile(r"\b(consumer|social|chat|community|media|travel|delivery|grocery|education|"
                            r"edtech|fitness|gaming|games|retail|e-?commerce|food|marketplace|music|streaming|dating|entertainment)\b",
                            re.I)),
    ("enterprise-saas", re.compile(r"\b(saas|software|enterprise|crm|hr|collaboration|productivity|design|"
                                   r"communications?|marketing tech|legal tech|workflow)\b", re.I)),
]


def sector_for(industry: str) -> str:
    for sector, rx in SECTOR_RULES:
        if rx.search(industry or ""):
            return sector
    return "other"
