# Manual steps for the owner

Everything in this repository is built, tested and deployed automatically, except the account steps
below, which need your logins. Do them in order. Each step says how to check that it worked.

## 1. Cloudflare: cache static paths (Free plan)

Dashboard → jobsboard.dev → Caching → Cache Rules → Create rule "static-cache":

- **Expression** (Edit expression):
  ```
  (http.host eq "jobsboard.dev") and (http.request.uri.path eq "/" or starts_with(http.request.uri.path, "/v1/") or starts_with(http.request.uri.path, "/stats") or starts_with(http.request.uri.path, "/feeds/") or starts_with(http.request.uri.path, "/badges/") or starts_with(http.request.uri.path, "/og/") or starts_with(http.request.uri.path, "/.well-known/") or starts_with(http.request.uri.path, "/data/") or http.request.uri.path eq "/mcp/server-card" or http.request.uri.path eq "/llms.txt")
  ```
- Cache eligibility: **Eligible for cache**
- Edge TTL: **Override origin, 15 minutes**
- Browser TTL: **Override origin, 5 minutes**
- Serve stale content while revalidating: **on**

Check: `curl -sI https://jobsboard.dev/v1/meta.json | grep -i cf-cache-status`, twice. The second should say `HIT`.

## 2. Cloudflare: rate-limit /mcp (the one free rule)

Security → Security rules → Rate limiting rules → Create:

- Expression: `(http.request.uri.path eq "/mcp")`
- Counting characteristic: IP. Period: 10 seconds. Requests: 30.
- Action: Block. Duration: 10 seconds.

## 3. Deploy the Worker (MCP + curl routes)

```sh
cd worker
npm ci
npx wrangler login
npx wrangler deploy
```

Check:
```sh
curl -s https://jobsboard.dev/mcp -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | head -c 300
curl jobsboard.dev/ai?limit=5
```

## Further steps

Phases 3, 5 and 8 add more steps here (registry DNS key, Origin Trial tokens, directory submissions,
launch).
