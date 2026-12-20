# Sources, terms and attribution

Every job on the board comes from a company's own public job board, read through the
applicant tracking system's documented public API, or, for Workday, through the JSON endpoint
behind the company's public career site (see below). Job content belongs to the employer that
posted it. The board shows the company name on every listing, and every Apply link opens the
employer's own posting: its careers site, or its page on the ATS. Nothing is scraped, nothing
needs sign-in, and no request carries credentials or cookies.

Terms and docs below were read on 2026-12-19. Re-check them before adding a source or if a
provider changes its API.

## Enabled

### Greenhouse Job Board API
- Endpoint: `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`
- Docs: https://docs.greenhouse.io/job-board.html
- Auth: none for reading. Only the application POST endpoint needs Basic Auth.
- Apply link: `absolute_url`. This is the employer's careers page (for example `stripe.com/jobs/...`)
  or `boards.greenhouse.io/{company}/...`.
- Rate limits: the docs say "Requests may be rate limited for security and traffic reasons" and
  give no numbers. We send at most 2 requests a second and back off on 429.
- Terms: the Job Board API page has no restriction on displaying or storing postings. Greenhouse's
  legal index (https://www.greenhouse.com/legal) does not cover the public Job Board API. Its
  Master Subscription Agreement applies to Greenhouse customers and was not reviewed.
- robots.txt (`boards-api.greenhouse.io`): only `/embed/` is disallowed.

### Lever Postings API
- Endpoint: `GET https://api.lever.co/v0/postings/{site}?mode=json&skip=N&limit=M`
- Docs: https://github.com/lever/postings-api
- Auth: none.
- Apply link: `hostedUrl`, which is `jobs.lever.co/{company}/{id}`, "Lever's hosted job posting page".
- Rate limits: the only documented limit is 2 application POSTs a second, which we never make.
  robots.txt sets `Crawl-delay: 1`, and we honour it with 1 request a second.
- Terms: the README says "all job postings in the `published` state are publicly viewable". It
  states no license or attribution terms.

### Ashby public job posting API
- Endpoint: `GET https://api.ashbyhq.com/posting-api/job-board/{job_board_name}`
- Docs: https://developers.ashbyhq.com/docs/public-job-posting-api
- Auth: none.
- Apply link: `jobUrl`, the "URL of the Ashby hosted page for this job" (`jobs.ashbyhq.com/{company}/{id}`).
- We skip jobs with `isListed: false`. The docs say those "should only be available via direct link".
- Rate limits and terms: none stated on the docs page.

### Workday career sites (owner-approved 2026-12-20; not a documented API)
- Endpoints: `POST https://{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` (job list)
  and `GET .../wday/cxs/{tenant}/{site}{externalPath}` (one job). These serve the company's public career
  site to any visitor. Workday publishes **no documented public job API**. The owner chose to use this
  endpoint anyway, knowing that, on 2026-12-20.
- Auth: none. No cookies, sessions or browser automation. robots.txt is checked for every URL, so a
  company whose robots.txt disallows the endpoint is skipped, never worked around.
- Load: the same 2 requests/second per host, at most 600 listed jobs and 30 detail requests per company
  per run. A 429 is respected: a refused list fails the board for that run (its jobs stay open), and a
  refused detail request stops detail requests for that company until the next run.
- Apply link: the job's page on the company's own career site, `https://{tenant}.{wdN}.myworkdayjobs.com/{site}/job/...`.
  The gate accepts it only when the host's tenant is that company.
- If Workday or a company objects, or the endpoint changes, switch the source off in `ingest/sources.py`.

## Recruitee, Pinpoint, HN "Who is hiring?" (requested by the owner, 2026-12-20)

- **Recruitee** careers-site API, `https://{slug}.recruitee.com/api/offers/` (docs.recruitee.com). robots.txt
  of each `{slug}.recruitee.com` is honoured (checked 2026-12-20: it disallows only `/v/`). The apply link is
  the offer's `careers_url`: the posting on `{slug}.recruitee.com` or the employer's own career domain.
  Recruiter mailbox addresses and application questions in the payload are never stored.
- **Pinpoint** careers-site feed, `https://{slug}.pinpointhq.com/postings.json` (developers.pinpointhq.com).
  robots.txt checked 2026-12-20: `/postings.json` is allowed. The apply link is the posting's own page.
- **Hacker News "Ask HN: Who is hiring?"** via the HN Algolia API (hn.algolia.com/api; no robots.txt) for
  the monthly thread by the `whoishiring` account. Only comments whose first line names a role and that
  link to an https page passing the gate (employer site or ATS page) are used; the link is the employer's,
  never news.ycombinator.com. These links are re-checked daily, at most 1 request a second per host
  (HEAD, or a 4 KB ranged GET when HEAD is refused). Only 404/410, a redirect to the home page, or a
  "position filled" phrase expire one.
- All three send the project's User-Agent, `JobsBoardDev/1.0 (+https://jobsboard.dev/about; open-ats-index)`,
  and use conditional GET (ETag) where the server supports it.

## Disabled, and why

| Source | Reason |
|---|---|
| SmartRecruiters Posting API | `https://api.smartrecruiters.com/robots.txt` allows only `LinkedInBot` (`User-agent: *` / `Disallow: /`). The worker exists (`ingest/smartrecruiters.py`) but stays off unless that changes or written permission is obtained. |
| Arbeitnow, Remotive, RemoteOK | Their job URLs point at their own sites (arbeitnow.com, remotive.com, remoteok.com), not the employer, so every record would fail the apply_url gate. Not enabled without the owner's approval and a terms review. |
| Adzuna | `redirect_url` points at adzuna.* rather than the employer. Its terms say "Any attempt to contact a third party, even where they provide listings content, will be considered a breach", so the employer link cannot be resolved. |
| Jobright.ai | Dropped entirely. No Jobright-derived data is kept. `jobright.ai` is on the aggregator blocklist. |

## How the rules are enforced in code
- `ingest/url_validator.py`: the apply_url gate (aggregators, redirectors, shorteners, non-https,
  and ATS pages belonging to another company are quarantined).
- `ingest/http.py`: anonymous requests with no Authorization header or cookies, robots.txt checked
  for every URL, at most 2 requests a second per host, and exponential backoff on 429 and 5xx.
- `ingest/sources.py`: a source runs only if it is listed there and enabled. Skipped sources are
  logged to the `ingest_log` table with the reason.
