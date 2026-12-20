# Social and outreach kit

Source: the project blueprint (Workstream 7 and section 5), adapted to what is built. Every number in a post comes
from that week's `https://jobsboard.dev/stats/stats.json` or `/v1/meta.json`; `<…>` marks where it goes. Never
reuse an example number from a template. Write posts and replies by hand: several communities ban AI-written text,
and HN does too.

## 30-day calendar (day 1 = MANUAL_STEPS done, Worker live)

| Day | What |
|---|---|
| 1–3 | Submit the slow queues: Official MCP Registry, Glama claim, Claude directory, ChatGPT, MCP Market, GitHub MCP email ([registry-submissions.md](registry-submissions.md)). Set repo topics: `mcp`, `mcp-server`, `agent-skills`, `gemini-cli-extension`, `claude-code`, `webmcp`, `open-data`, `job-board`, `greenhouse`, `ashby`, `lever`. |
| 4–14 | Let hourly collection run; watch `/stats` fill (lifespans need closed postings past the first week; velocity needs 30 days). Run the comparative benchmark if you decide to (MANUAL_STEPS 7). Record a 15-second terminal GIF: `curl -sL jobsboard.dev/ai`, then `claude mcp add …`, then the scout skill. |
| 15 | Awesome-list and skill-list PRs (after the Glama listing and the footer link are live). |
| 16 | Pre-launch check (show-hn.md blockers). Pitch Console.dev and Changelog News. |
| 17 (Tue) | Show HN + X thread at the same time. Stay 4–6 hours replying. |
| 18 | r/ClaudeAI, r/LocalLLaMA, r/SideProject (rules below), using fixes from HN feedback. |
| 19 | LinkedIn carousel; personal notes to newsletters and creators. |
| 20 (Sat) | r/webdev Showoff Saturday technical write-up. |
| 21–30 | Weekly receipts every Tuesday (X + LinkedIn), merge `data/companies.csv` PRs. |
| 30–60 | Data-only post for r/cscareerquestions / r/ExperiencedDevs; long-form pitch to The Pragmatic Engineer. |

## Subreddit guardrails (as summarized in the blueprint; read each sub's current rules before posting)

- **r/ClaudeAI**: allowed if built with/for Claude, free to try, and the post explains how it works; ~100 karma.
  Lead with the Claude Code / Cursor / MCP mention data, then the free MCP server and local skill.
- **r/ClaudeCode**: plain project links go to the weekly showcase thread; standalone posts must explain the build.
- **r/LocalLLaMA**: at most 1 in 10 of your posts self-promotional, disclose ownership. Angle: token cost of raw
  job-board HTML vs. plain Markdown; resume never leaves the machine.
- **r/SideProject**: "I built …" title, demo GIF, one specific feedback question; never a bare link.
- **r/webdev**: Showoff Saturday only, with the flair; technical write-up (WebMCP `document.modelContext`, static
  site on $0 hosting); no ad copy; no AI-written text.
- **r/cscareerquestions / r/ExperiencedDevs** (day 30–60 only): data post with full tables in the text, no
  product pitch; mention the dataset only if allowed or asked. Account age/karma minimums apply.

## X thread (6 posts)

1. I built a tech job board for humans *and* AI agents: <N> roles from <N> employers' own ATS boards, hourly, no
   login wall, every link goes to the employer. Try: `curl -sL jobsboard.dev/ai` [terminal GIF]
2. How many tokens does an agent burn to read 10 job listings? Our own Markdown feed: <tokens>/job. [benchmark
   chart; only with the published comparative run]
3. This week: <x>% of open roles were first seen in the last 7 days; <y>% have been open 60+ days or reposted.
   That's an observation, not a verdict: many are evergreen reqs. [longevity chart PNG]
4. Runs on $0/month: GitHub Actions + Pages behind Cloudflare's free CDN, a free Worker only for /mcp. No LLM in
   the pipeline. [architecture diagram]
5. Want matches for your resume without uploading it? `npx skills add sanketmuchhala/jobboard`
6. Live: jobsboard.dev · Code (MIT): github.com/sanketmuchhala/jobboard · weekly data (CC-BY-4.0): jobsboard.dev/stats

Put the link in the reply or a card with the week's OG image. Tag only accounts that are directly relevant to a
technical post (for example the WebMCP one).

## LinkedIn carousel (7 slides, PDF)

1. Title: "What <N> direct-ATS tech job postings looked like this week"
2. Fresh vs. long-open by category (longevity chart)
3. How long roles stay up before they close (lifespan chart, with n)
4. Which AI coding tools employers name in job descriptions (tool chart)
5. Pay and visa transparency by ATS (U.S. roles)
6. How it is measured: public ATS snapshots, no surveys, observations not judgments
7. jobsboard.dev/stats · free, open data (link also in the first comment)

## 4-sentence pitch (newsletters and creators)

> jobsboard.dev is a free, open tech job board that serves <N> roles straight from employers' own ATS boards to
> humans, `curl` and AI agents (remote MCP, no auth). This week's data: <one checked surprising number from
> stats.json>. Try it in 10 seconds: `claude mcp add --transport http jobsboard https://jobsboard.dev/mcp`. No
> sponsorship, no ask: sharing in case it is useful to your readers.

Targets named in the blueprint: Console.dev (console.dev/submit), Changelog News (changelog.com/news/submit),
Hacker Newsletter (picks from HN), TLDR AI/Dev, Latent Space / AINews, Ben's Bites, Simon Willison (open-CORS
Parquet + read-only MCP angle), The Pragmatic Engineer (day 60 longitudinal study), and creators IndyDevDan,
Cole Medin, Nate Herk, Nick Saraev, Simon Scrapes. One personal note each; no mass mail.

## Weekly chart captions (fill from stats.json)

1. **Longevity**: "This week <x>% of open <category> roles on employers' own boards were first seen in the last 7
   days; <y>% had been open 60+ days or reposted. Evergreen reqs explain part of that, which is why we publish
   raw days open and repost counts instead of guessing intent. jobsboard.dev/stats"
2. **Lifespan**: "Median time from first sighting to removal: <role> <d> days (n=<n>), <role> <d> days (n=<n>).
   Postings from our first week are excluded unless the ATS dated them. jobsboard.dev/stats"
3. **AI tools**: "Share of hiring employers naming each tool in a live job description: Claude Code <a>%,
   Cursor <b>%, MCP <c>%. Whole-word matches with context rules, open for anyone to audit. jobsboard.dev/stats"
4. **Transparency**: "<p>% of open U.S. tech roles on <ATS> boards state pay; <v>% say nothing about visa
   sponsorship. Filter to roles that state both: jobsboard.dev"
5. **Velocity**: "Across <n> employers we have tracked for the full 30 days (new boards don't move the
   baseline): <company> <+x>%, <company> <−y>% net open roles. jobsboard.dev/stats"
