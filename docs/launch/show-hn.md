# Show HN kit

Source: the project blueprint (`Agent-Native Job Board Blueprint.md`, section 5), updated to what is actually built.
Fill every `<…>` on launch day from live data, for example `curl -s https://jobsboard.dev/v1/meta.json` and
`https://jobsboard.dev/stats/stats.json`. Do not post numbers you have not just checked.

## Before posting (blockers)

- [ ] Cloudflare Worker deployed: `curl -sL jobsboard.dev/ai` prints a table and `claude mcp add …` lists 6 tools
      (MANUAL_STEPS section 3). Until then, only the static links work: do not launch on the MCP angle without it.
- [ ] The hourly collection has stored successfully for at least 24 hours (Actions → "Hourly ingest" green).
- [ ] `/stats` shows the current week; the AI-tool chart is non-zero (it needs the 1.3 enrichment backfill).
- [ ] The top 20 apply links on the homepage open the employer's page.
- [ ] `cf-cache-status: HIT` on `/`, `/stats/`, `/v1/jobs.json`, `/v1/ai.md` (Cloudflare cache rules).

## Titles (ranked)

1. Show HN: Jobsboard.dev – Zero-login-wall tech jobs via remote MCP, curl, and direct ATS feeds
2. Show HN: The first WebMCP-native tech job board ($0 static GitHub Pages + Cloudflare Workers MCP)
3. Show HN: We benchmarked AI agent token costs across job boards and built an open $0 alternative
   (only after the comparative benchmark has been run and published; see benchmark/README.md)
4. Show HN: Live repost and link-decay tracker for <N> direct-ATS tech jobs (open JSON/MCP/curl)
5. Show HN: Serving <N> hourly direct-ATS tech jobs over MCP, WebMCP, and curl for $0/month

Plain titles only: no exclamation marks, no superlatives you cannot back up ("first" in #2 needs to be true on
the day; drop the word if unsure).

## First comment (post it yourself, by hand)

> Hey HN, I built jobsboard.dev because every time I pointed a coding agent (or myself) at the big job boards I hit
> login walls, tracking redirects, bot checks, tens of thousands of tokens of HTML, and the same "new" roles
> reposted again and again.
>
> What it is:
> - Tech jobs from <N> employers' own public ATS boards (Greenhouse, Lever, Ashby and Workday), polled hourly by
>   GitHub Actions, classified by a deterministic classifier. No LLM calls anywhere in the pipeline.
> - Every Apply link is the employer's own ATS page: no redirect funnels, no tracking parameters, no auto-apply.
> - Observational history: first seen, days open, closures confirmed on two consecutive polls, and 90-day reposts,
>   so you can hide long-open or recycled roles. That is an observation, not a claim about any employer's intent:
>   big teams keep evergreen reqs open.
>
> Try it (no sign-up, no key):
> 1. `curl -sL jobsboard.dev/ai` (or /fresh, /remote, /h1b)
> 2. `claude mcp add --transport http jobsboard https://jobsboard.dev/mcp` (stateless Streamable HTTP; also
>    Cursor, VS Code, Gemini CLI)
> 3. `npx skills add sanketmuchhala/jobboard`: a resume-matching skill that reads your resume locally and never
>    uploads it
> 4. Plain files: https://jobsboard.dev/v1/ai.md, https://jobsboard.dev/v1/jobs.json, weekly Parquet you can query
>    from DuckDB-WASM
>
> How it is $0/month: GitHub Actions + GitHub Pages behind Cloudflare's free CDN for everything static; a free
> Cloudflare Worker only for /mcp and the short curl routes; the SQLite ledger lives in a GitHub release.
>
> Honest limitations:
> - Coverage is <N> boards. Adding a public Greenhouse/Lever/Ashby board is a one-line PR to data/companies.csv
>   that CI checks.
> - Pay and visa fields come from ATS fields and strict patterns; they stay empty when the employer is silent.
> - Workday comes from the JSON behind its career sites, which is not a documented API; it is rate-limited and
>   only <N> tenants are on it.
>
> Feedback I'd love: the MCP tool schemas, repost-detection edge cases, and which employers or ATSs to add next.

## Anti-ban checklist

- Post Tuesday–Thursday around 8:30–9:30 AM US Eastern, or Sunday morning; keep 4–6 hours free to reply.
- Never ask anyone to upvote or comment, never share the link in group chats asking for votes.
- Write every reply yourself. Do not paste AI-generated replies.
- No landing page, waitlist or sign-up: the link goes straight to the live board.
- Answer criticism with facts and fixes; state limitations before others do.
- One launch. If it sinks, do not repost the same thing; ship something new and launch that.
