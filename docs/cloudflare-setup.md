# Cloudflare setup (Free plan)

jobsboard.dev is a GitHub Pages site behind Cloudflare, plus one Worker bound to seven exact paths. On the
Free plan the Worker allows 100,000 requests a day, so every static file must be served from Cloudflare's
cache and never reach the Worker. Three dashboard settings and one deploy do that. All are free.

```
browser / agent ──► Cloudflare edge ──┬─ /mcp, /mcp/server-card, /ai, /h1b, /remote, /fresh, /backend ──► Worker
                                      │      (Worker reads /v1/*.json through L1 memory → L2 PoP cache → Pages)
                                      └─ everything else ──► Cache Rule (15 min edge TTL) ──► GitHub Pages
```

## 1. Cache Rule #1: "static-cache"

Dashboard → jobsboard.dev → **Caching → Cache Rules → Create rule**. Name: `static-cache`.
"Edit expression" and paste:

```
(http.host eq "jobsboard.dev") and (http.request.uri.path eq "/" or starts_with(http.request.uri.path, "/v1/") or starts_with(http.request.uri.path, "/stats") or starts_with(http.request.uri.path, "/feeds/") or starts_with(http.request.uri.path, "/badges/") or starts_with(http.request.uri.path, "/og/") or starts_with(http.request.uri.path, "/.well-known/") or starts_with(http.request.uri.path, "/data/") or starts_with(http.request.uri.path, "/spec") or starts_with(http.request.uri.path, "/skills/") or starts_with(http.request.uri.path, "/jobs/") or starts_with(http.request.uri.path, "/roles/") or http.request.uri.path in {"/llms.txt" "/robots.txt" "/sitemap.xml" "/import.html"})
```

Then:

| Setting | Value |
| --- | --- |
| Cache eligibility | Eligible for cache |
| Edge TTL | Ignore cache-control header and use this TTL: **15 minutes** |
| Browser TTL | Override origin: **5 minutes** |
| Serve stale content while revalidating | **On** |
| Cache key: ignore query string | **Off** (the board's filters live in the URL fragment and query) |

Data changes at most hourly, so a 15-minute edge copy is never more than 15 minutes behind Pages.

## 2. Rate Limiting Rule #1 (the one rule the Free plan includes)

**Security → Security rules → Rate limiting rules → Create rule**. Name: `mcp-burst`.

| Setting | Value |
| --- | --- |
| Expression | `(http.request.uri.path eq "/mcp")` |
| Counting characteristics | IP |
| Period | 10 seconds |
| Requests | 30 |
| Action | Block |
| Duration | 10 seconds |

30 requests in 10 seconds from one IP is far above any real agent session (a search plus a few get_job
calls) and stops runaway loops from using the daily Worker quota.

## 3. Deploy the Worker

```sh
cd worker
npm ci
npm test                       # 46 tests, no network
npx wrangler login             # opens the browser once
npx wrangler deploy            # creates the 7 routes on the jobsboard.dev zone
```

`wrangler.jsonc` binds only exact paths (`jobsboard.dev/mcp`, not `jobsboard.dev/*`). Never add a wildcard
route: it would send every static request through the Worker.

## 4. Verify

```sh
# Static files are edge-cached: run twice, the second should print HIT
curl -sI https://jobsboard.dev/v1/meta.json | grep -i cf-cache-status
curl -sI https://jobsboard.dev/v1/index-compact.json | grep -i cf-cache-status

# The server card is JSON (served by the Worker)
curl -sI https://jobsboard.dev/mcp/server-card | grep -i content-type        # application/json

# MCP: initialize and list tools
curl -s https://jobsboard.dev/mcp -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'
curl -s https://jobsboard.dev/mcp -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | head -c 400; echo

# Terminal, Markdown and browser behaviour
curl -sL "jobsboard.dev/ai?limit=5"
curl -s -H 'accept: text/markdown' https://jobsboard.dev/remote | head -20
curl -sI -A 'Mozilla/5.0' https://jobsboard.dev/h1b | grep -i location     # ?tag=h1b

# Rate limit: the 31st request inside 10 s should be 429
for i in $(seq 1 35); do curl -s -o /dev/null -w '%{http_code} ' -X POST https://jobsboard.dev/mcp \
  -H 'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"ping"}'; done; echo

# Connect an agent
claude mcp add --transport http jobsboard https://jobsboard.dev/mcp
```

## Quota arithmetic

Only the seven Worker paths count against the 100,000 daily requests. The Worker's own reads of
`/v1/*.json` are subrequests (not billed as requests) and mostly hit L1 memory or the PoP cache. Static
traffic (the board, `/v1`, feeds, badges) costs nothing. If the Worker ever exceeds the quota, Cloudflare
returns an error for those seven paths only; the site and all data files keep working.
