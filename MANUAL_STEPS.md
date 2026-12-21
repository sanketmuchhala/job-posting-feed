# Manual steps for the owner

Everything in this repository is built, tested and deployed automatically, except the account steps
below, which need your logins. Do them in order. Each step says how to check that it worked.

## Launch checklist (short version)

1. Cloudflare cache rule for static paths (section 1).
2. Cloudflare rate-limit rule on `/mcp` (section 2).
3. ~~Deploy the Worker~~ done (`/mcp` and `/ai` live). **Redeploy now** for the full-coverage search
   (commit 70fcb6a): `cd worker && npm run deploy`. After it succeeds, set `INDEX_FORMAT = 2` in
   `ingest/artifacts.py` so `v1/index-compact.json` holds every role (the deployed Worker reads only format 1) (section 3).
4. ~~Official MCP Registry: DNS TXT on the apex, `mcp-publisher publish`~~ done: the registry lists
   `dev.jobsboard/jobs` (section 4).
5. ~~Claim the server on Glama, then update the footer link and README badge~~ done: listed at
   glama.ai/mcp/connectors/dev.jobsboard/jobs, rated A; footer link and README badge point there (section 5).
6. Add repository topics (`gemini-cli-extension`, `mcp`, `mcp-server`, `agent-skills`, `claude-code`, `webmcp`,
   `open-data`, `job-board`) (section 5 and docs/launch/registry-submissions.md).
7. Register the WebMCP Origin Trial and put the token in `config/webmcp_tokens.json` (section 6).
8. Decide on the comparative token-cost benchmark and run it if you approve (section 7).
9. Work through the free directory submissions in docs/launch/registry-submissions.md (slow queues first).
10. Launch when the docs/launch/show-hn.md blockers are all checked.
Steps 1-3 are described in full, with verification commands, in [docs/cloudflare-setup.md](docs/cloudflare-setup.md).

## 1. Cloudflare: cache static paths (Free plan)

Dashboard → jobsboard.dev → Caching → Cache Rules → Create rule "static-cache":

- **Expression**: copy it from [docs/cloudflare-setup.md](docs/cloudflare-setup.md#1-cache-rule-1-static-cache).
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
curl -sL "jobsboard.dev/ai?limit=5"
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
mcp-publisher login dns --domain jobsboard.dev --private-key "$(openssl pkey -in ~/jobsboard-registry.pem -outform DER | tail -c 32 | xxd -p -c 64)"
mcp-publisher publish                            # reads server.json
```

## 5. Glama, Gemini CLI gallery, Claude Code marketplace

- Glama: done. Listing https://glama.ai/mcp/connectors/dev.jobsboard/jobs (badge
  .../badges/score.svg answered 200 image/svg+xml on 2026-12-21: "rated A", 6 tools). The shared footer
  (`ingest/seo.py` GLAMA) and the README hero badge and link point there.
- Gemini CLI: add the GitHub topic `gemini-cli-extension` to the repository (Settings → About → Topics). The
  gallery indexes repositories with a root `gemini-extension.json`. Install check:
  `gemini extensions install https://github.com/sanketmuchhala/jobboard`.
- Claude Code: nothing to submit. Users run `/plugin marketplace add sanketmuchhala/jobboard`, then
  `/plugin install jobsboard@jobsboard`.

## 6. WebMCP Origin Trial token (Chrome)

1. Open https://developer.chrome.com/origintrials, sign in, find the WebMCP trial and register origin
   `https://jobsboard.dev` (no subdomain matching needed).
2. Paste the token string into `config/webmcp_tokens.json` → `"tokens": ["<token>"]`, commit, push. The next deploy
   adds `<meta http-equiv="origin-trial">` to the board.
3. Check: `uv run python scripts/check_origin_trial.py` prints the expiry. The weekly workflow fails 21 days
   before it, as a reminder to renew.

## 7. Token-cost benchmark (third-party targets)

The harness is in `benchmark/`; it has only been run against jobsboard.dev's own endpoints. Before the comparative
run, decide (it sends logged-out requests to other companies' sites; robots.txt is honoured in code):

1. ~~Fill in URLs for `jobo_mcp` and `stablejobs`~~ done (2026-12-21; measured `http_401` / `http_402` logged out).
   Still to do: check the MeetFrank URL from the brief.
2. Read each target's terms of service; remove any target whose terms forbid automated access even when robots.txt
   allows it.
3. Run `uv run --with tiktoken python benchmark/run_benchmark.py`, then `benchmark/render_chart.py`, and
   optionally `benchmark/scan_readiness.py`; commit `benchmark/results/` (aggregate numbers only).
4. Deploy the Worker first (section 3), or `jobsboard_mcp` is recorded as `http_405` (Pages does not accept POST).

## 8. Directory submissions and launch

- Submissions (14 free listings, what each needs, what to skip): [docs/launch/registry-submissions.md](docs/launch/registry-submissions.md).
- Show HN titles, first comment, blockers and rules: [docs/launch/show-hn.md](docs/launch/show-hn.md).
- 30-day calendar, subreddit rules, X thread, carousel, pitches, weekly captions:
  [docs/launch/social-and-outreach.md](docs/launch/social-and-outreach.md).
- Railway: nothing to do; it redeploys from `main`. The hourly GitHub ingest and the Sunday "Weekly receipts"
  workflow run on their own.
