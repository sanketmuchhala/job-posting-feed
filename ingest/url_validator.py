"""The validation gate: every stored apply_url must open the employer's own posting.

Accepted:
- "employer": the employer's own domain (stripe.com/jobs/..., careers.airbnb.com/...).
- "ats": the ATS-canonical page for that employer, e.g. jobs.lever.co/{company}/...,
  jobs.ashbyhq.com/{company}/..., jobs.smartrecruiters.com/{Company}/...,
  boards.greenhouse.io/{company}/... The first path segment must be the company's own board slug.

Rejected (the record is quarantined, never stored as a job): aggregators and job sites,
redirectors, link shorteners, tracking hosts, non-https links, credentials in the URL,
IP-address hosts, ATS pages that belong to a different company, lookalike hosts that embed a
known ATS/aggregator domain in front of another domain (boards.greenhouse.io.example.com), and
URLs whose query carries another absolute URL (example.com/redirect?url=https://...).
"""

from __future__ import annotations

import ipaddress
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

UrlKind = Literal["employer", "ats"]

SHORTENERS = {
    "bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "buff.ly", "lnkd.in", "rebrand.ly", "is.gd", "cutt.ly",
    "shorturl.at", "tiny.cc", "rb.gy", "t.ly", "s.id", "bl.ink", "short.io", "trib.al", "dlvr.it",
}
AGGREGATORS = {
    "jobright.ai", "indeed.com", "linkedin.com", "glassdoor.com", "ziprecruiter.com", "simplyhired.com",
    "monster.com", "talent.com", "jooble.org", "careerbuilder.com", "remotive.com", "remoteok.com", "remoteok.io",
    "arbeitnow.com", "builtin.com", "wellfound.com", "angel.co", "dice.com", "joinhandshake.com", "lensa.com",
    "snagajob.com", "jobleads.com", "neuvoo.com", "jobs2careers.com", "jobget.com", "learn4good.com",
    "weworkremotely.com", "workingnomads.com", "himalayas.app", "otta.com", "welcometothejungle.com",
    "levels.fyi", "teal.com", "jobgether.com", "jobot.com", "adzuna.com", "careerjet.com", "getwork.com",
    "careerpuck.com",
    # click trackers and redirect services
    "appcast.io", "recruitics.com", "clickcast.com", "joveo.com", "pandologic.com",
    "google.com", "goo.gle", "facebook.com", "lnk.to", "redirect.li",
}
AGGREGATOR_PREFIXES = ("adzuna.", "indeed.", "glassdoor.", "jooble.", "careerjet.")

# ATS hosts whose first path segment is the employer's board slug.
ATS_HOSTS = {
    "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever", "jobs.eu.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "jobs.smartrecruiters.com": "smartrecruiters", "careers.smartrecruiters.com": "smartrecruiters",
}
# ATS-owned hosts that are not employer job pages (APIs, embeds, application back ends).
ATS_NON_PAGES = {"boards-api.greenhouse.io", "api.lever.co", "api.eu.lever.co", "api.ashbyhq.com",
                 "api.smartrecruiters.com",
                 "app.greenhouse.io", "hire.lever.co", "api.recruitee.com", "app.recruitee.com", "app.pinpointhq.com"}
# ATS hosts where the employer's board is the first host label: {company}.recruitee.com, {company}.pinpointhq.com.
SUBDOMAIN_ATS = {"recruitee.com": "recruitee", "pinpointhq.com": "pinpoint"}

TRACKING_PARAMS = {"ref", "source", "src", "gh_src", "lever-source", "lever-origin", "fbclid", "gclid", "trk",
                   "mc_cid", "mc_eid", "oga"}


# Domains that must only ever appear as the registrable end of a host; seeing one earlier in a host
# (boards.greenhouse.io.example.com, indeed.com-jobs.example) means a lookalike.
BRAND_DOMAINS = ({"greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "myworkdayjobs.com",
                  "recruitee.com", "pinpointhq.com"}
                 | AGGREGATORS | SHORTENERS)


class UrlRejected(ValueError):
    pass


def _host_in(host: str, domains: set[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _lookalike(host: str) -> str | None:
    for d in BRAND_DOMAINS:
        if host == d or host.endswith("." + d):
            continue
        h = "." + host
        if f".{d}." in h or f".{d}-" in h:
            return d
    return None


def _embedded_url(query: str) -> str | None:
    """Return a query value that is itself an absolute URL (a redirect target), if any."""
    for _, value in parse_qsl(query, keep_blank_values=True):
        v = value.strip().lower()
        if v.startswith(("http://", "https://", "//")) or v.startswith(("http%3a", "https%3a")):
            return value[:120]
    return None


def clean_url(url: str) -> str:
    """Drop tracking parameters and the fragment. Job IDs such as gh_jid are kept."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), ""))


def classify_url(url: str, company_slug: str = "") -> UrlKind:
    """Return "employer" or "ats", or raise UrlRejected with the reason."""
    if not url or not isinstance(url, str):
        raise UrlRejected("missing apply_url")
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise UrlRejected(f"not https: {url[:200]}")
    if parts.username or parts.password:
        raise UrlRejected("credentials in URL")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or "." not in host or _is_ip(host):
        raise UrlRejected(f"bad host: {host or url[:200]}")
    if _host_in(host, SHORTENERS):
        raise UrlRejected(f"link shortener: {host}")
    if _host_in(host, AGGREGATORS) or host.startswith(AGGREGATOR_PREFIXES) or ".adzuna." in host:
        raise UrlRejected(f"aggregator or redirector: {host}")
    brand = _lookalike(host)
    if brand:
        raise UrlRejected(f"lookalike host embeds {brand}: {host}")
    target = _embedded_url(parts.query)
    if target:
        raise UrlRejected(f"redirect target in query: {target}")
    if host in ATS_NON_PAGES:
        raise UrlRejected(f"ATS API or app host, not a job page: {host}")
    if host.endswith(".myworkdayjobs.com"):
        # {tenant}.{wdN}.myworkdayjobs.com/{site}/job/...: the tenant label must be the company's own.
        labels = host.split(".")
        if len(labels) != 4 or not labels[1].startswith("wd"):
            raise UrlRejected(f"not a Workday career-site host: {host}")
        if parts.path.startswith("/wday/"):
            raise UrlRejected(f"Workday API path, not a job page: {url[:200]}")
        if not parts.path.strip("/"):
            raise UrlRejected(f"Workday URL without a career site: {url[:200]}")
        if company_slug and labels[0] != company_slug.lower():
            raise UrlRejected(f"Workday page belongs to {labels[0]!r}, not {company_slug!r}")
        return "ats"
    for domain in SUBDOMAIN_ATS:
        if host.endswith("." + domain):
            labels = host[: -len(domain) - 1].split(".")
            if len(labels) != 1 or labels[0] in ("www", "api", "app"):
                raise UrlRejected(f"not a {SUBDOMAIN_ATS[domain]} careers host: {host}")
            if company_slug and labels[0] != company_slug.lower():
                raise UrlRejected(f"{SUBDOMAIN_ATS[domain]} page belongs to {labels[0]!r}, not {company_slug!r}")
            if not parts.path.strip("/"):
                raise UrlRejected(f"{SUBDOMAIN_ATS[domain]} URL without a posting: {url[:200]}")
            return "ats"
    if host in ATS_HOSTS:
        segment = parts.path.strip("/").split("/", 1)[0]
        if not segment:
            raise UrlRejected(f"ATS URL without a company board: {url[:200]}")
        if company_slug and segment.lower() != company_slug.lower():
            raise UrlRejected(f"ATS page belongs to {segment!r}, not {company_slug!r}")
        return "ats"
    return "employer"


# Sources whose single "board" carries many employers' links (HN "Who is hiring?"): the board slug cannot
# own those URLs, so the gate checks them without a slug (every other rule still applies).
MULTI_EMPLOYER = {"hn_whoishiring"}


def owner_slug(ats: str, company_slug: str) -> str:
    return "" if ats in MULTI_EMPLOYER else company_slug


def is_direct(url: str, company_slug: str = "") -> bool:
    try:
        classify_url(url, company_slug)
    except UrlRejected:
        return False
    return True


URL_RANK = {"employer": 2, "ats": 1}
