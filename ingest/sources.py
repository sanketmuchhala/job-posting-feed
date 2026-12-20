"""Which ATS sources may run. A source runs only when it is listed here with enabled=True.

Terms were read on 2026-12-19 (see ATTRIBUTION.md). A source whose terms forbid storing or
displaying postings, or whose links do not reach the employer directly, stays disabled and
is logged as skipped; it is never worked around. Add a source only after the owner approves it.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType

from ingest import ashby, greenhouse, hn, lever, pinpoint, recruitee, smartrecruiters, workday


@dataclass(frozen=True)
class Source:
    name: str
    enabled: bool
    worker: ModuleType | None
    docs: str
    note: str


SOURCES: dict[str, Source] = {
    "greenhouse": Source("greenhouse", True, greenhouse, "https://docs.greenhouse.io/job-board.html",
                         "Public Job Board API; absolute_url is the employer's posting."),
    "lever": Source("lever", True, lever, "https://github.com/lever/postings-api",
                    "Public Postings API; hostedUrl is the employer's hosted posting. robots.txt Crawl-delay 1."),
    "ashby": Source("ashby", True, ashby, "https://developers.ashbyhq.com/docs/public-job-posting-api",
                    "Public job posting API; jobUrl is the employer's hosted posting."),
    # Approved by the owner on 2026-12-20. Not a documented API: the JSON endpoint behind public career sites.
    "workday": Source("workday", True, workday, "https://{tenant}.{wdN}.myworkdayjobs.com/{site} (no public API docs)",
                      "Career-site JSON endpoint; robots.txt honoured per tenant; apply URL is the company's own "
                      "Workday job page."),
    # Requested by the owner in the master prompt of 2026-12-20; robots.txt checked that day (allowed).
    "recruitee": Source("recruitee", True, recruitee, "https://docs.recruitee.com/reference/offers",
                        "Careers-site offers API; {slug}.recruitee.com/robots.txt disallows only /v/; careers_url is "
                        "the employer's posting."),
    "pinpoint": Source("pinpoint", True, pinpoint, "https://developers.pinpointhq.com/docs/job-board-api",
                       "Careers-site postings.json; {slug}.pinpointhq.com/robots.txt allows it; url is the posting."),
    "hn_whoishiring": Source("hn_whoishiring", True, hn, "https://github.com/HackerNews/API ; https://hn.algolia.com/api",
                             "Monthly 'Who is hiring?' thread via the HN Algolia API; only comments that name a role "
                             "and link to the employer's own page."),
    # Disabled: https://api.smartrecruiters.com/robots.txt allows only LinkedInBot ("User-agent: * Disallow: /").
    # The worker stays so it can be switched on if that changes or written permission is obtained.
    "smartrecruiters": Source("smartrecruiters", False, smartrecruiters,
                              "https://developers.smartrecruiters.com/docs/posting-api",
                              "Disabled: api.smartrecruiters.com/robots.txt disallows all agents except LinkedInBot."),
    # Listed in the brief but disabled: their links point at their own sites, which the gate rejects.
    "arbeitnow": Source("arbeitnow", False, None, "https://www.arbeitnow.com/api/job-board-api",
                        "Disabled: job URLs point at arbeitnow.com, not the employer."),
    "remotive": Source("remotive", False, None, "https://remotive.com/api/remote-jobs",
                       "Disabled: job URLs point at remotive.com, not the employer."),
    "remoteok": Source("remoteok", False, None, "https://remoteok.com/api",
                       "Disabled: job URLs point at remoteok.com, not the employer."),
}
