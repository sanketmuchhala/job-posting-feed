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

## 4. Official MCP Registry (namespace `dev.jobsboard/*`)

The registry proves you own jobsboard.dev with a DNS TXT record signed by an Ed25519 key. The private key
stays on your machine: never commit it (`*.key` and `*.pem` are git-ignored).

```sh
brew install mcp-publisher                       # or the release binary from modelcontextprotocol/registry
openssl genpkey -algorithm Ed25519 -out ~/jobsboard-registry.pem
echo "v=MCPv1; k=ed25519; p=$(openssl pkey -in ~/jobsboard-registry.pem -pubout -outform DER | tail -c 32 | base64)"
```

Cloudflare → DNS → add a TXT record on `jobsboard.dev` with that printed value. Then, after the Worker is live
(step 3), from the repository root:

```sh
mcp-publisher login dns --domain jobsboard.dev --private-key "$(openssl pkey -in ~/jobsboard-registry.pem -noout -text | grep -A3 priv: | tail -n +2 | tr -d ' :\n')"
mcp-publisher publish                            # reads server.json
```

## 5. Glama, Gemini CLI gallery, Claude Code marketplace

- Glama: sign in at glama.ai with GitHub, add the server `https://jobsboard.dev/mcp` and claim it with the
  repository's `glama.json` (maintainer `sanketmuchhala`). The connector page should then be
  `https://glama.ai/mcp/connectors/dev.jobsboard/jobs`, which the site footer links to (phase 5).
- Gemini CLI: add the GitHub topic `gemini-cli-extension` to the repository (Settings → About → Topics). The
  gallery indexes repositories with a root `gemini-extension.json`. Install check:
  `gemini extensions install https://github.com/sanketmuchhala/jobboard`.
- Claude Code: nothing to submit. Users run `/plugin marketplace add sanketmuchhala/jobboard`, then
  `/plugin install jobsboard@jobsboard`.

## Further steps

Phases 5 and 8 add more steps here (Origin Trial tokens, directory submissions, launch).
