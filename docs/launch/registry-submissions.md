# Registry and directory submissions (all free)

Source: the project blueprint (Workstream 3), checked against what this repository ships. Statuses, review times
and audience sizes below are the blueprint's December 2026 claims, not verified here: check each page before you
rely on it. Prerequisite for every MCP listing: the Worker is deployed and `https://jobsboard.dev/mcp` answers
`initialize` (MANUAL_STEPS section 3).

Order: submit the slow, manual queues first (two weeks before Show HN), automated ones any time.

| # | Where | What to do | Files in this repo |
|---|---|---|---|
| 1 | Official MCP Registry (registry.modelcontextprotocol.io) | `brew install mcp-publisher`; generate an Ed25519 key; add the DNS TXT record on the **apex** `jobsboard.dev`; `mcp-publisher login dns --domain jobsboard.dev --private-key <hex>`; `mcp-publisher publish`. Versions are immutable: bump `version` for every change. Full steps: MANUAL_STEPS section 4. | `server.json` (name `dev.jobsboard/jobs`) |
| 2 | Glama (glama.ai/mcp/connectors) | Add the connector URL, set test auth to None, claim it (GitHub sign-in), upload a thumbnail, fill publisher info. Then link the listing from the site footer and add its badge to the README. Aim for A/A/A: MIT license, tool descriptions and annotations, active CI. | `glama.json`, `LICENSE` |
| 3 | GitHub MCP Registry (github.com/mcp) | After #1: email partnerships@github.com with the repo URL, the live endpoint (no auth) and the docs link. | — |
| 4 | skills.sh (Vercel `skills` CLI) | Nothing to submit: the listing appears after the first `npx skills add sanketmuchhala/jobboard`. | `skills/local-resume-job-scout/SKILL.md` |
| 5 | MCP Market (mcpmarket.com) | Submit the repo URL with the free form (skip the paid fast-track). One repo holds both the server and the skill. | — |
| 6 | Claude Connectors directory (claude.ai/directory) | Submit the HTTPS endpoint, privacy policy URL, docs URL, icon, support email, ≤200-char description. Requirements per the blueprint: a title on every tool, names ≤64 chars, `readOnlyHint: true`. | `.claude-plugin/marketplace.json` |
| 7 | ChatGPT apps/plugins (platform.openai.com) | Verified account; serve the domain token at `/.well-known/openai-apps-challenge`; manifest, privacy policy, 5 positive + 3 negative test cases, short video. Do not put "MCP" or "Plugin" in the product name. The server already has `search` and `fetch` for Deep Research. | needs a token file (add to `web/.well-known/` when issued) |
| 8 | Gemini CLI extension gallery | Add the GitHub topic `gemini-cli-extension`; run `gemini extensions validate`. Indexing is automatic. | `gemini-extension.json` (repo root) |
| 9 | punkpeye/awesome-remote-mcp-servers | Star the repo; the **website** must link to the Glama listing (README alone does not count); PR with the Glama badge, 🔓 marker and a ≤120-char sentence ending in a period; the live endpoint must pass their CI `initialize` check. | footer link in `web/index.html` |
| 10 | Cline MCP Marketplace (github.com/cline/mcp-marketplace) | Open an issue "[Server Submission]: jobsboard.dev" with the repo URL, a 400×400 PNG logo, why it is useful, and an MCP Inspector CLI transcript. | — (make the logo) |
| 11 | cursor.directory | Submit with the "Add to Cursor" deeplink from the README. | README |
| 12 | Neuronto ARD | `curl -X POST https://neuronto.com/submit -H 'content-type: application/json' -d '{"domain":"jobsboard.dev"}'` (the blueprint's command); it checks `/.well-known/ard.json` and the live tools/list. | `web/.well-known/ard.json` |
| 13 | mcpservers.org | Free form only (skip the paid fast-track). | — |
| 14 | Skill lists | Alphabetical PRs adding `local-resume-job-scout` to VoltAgent/claude-code-skills, ComposioHQ/awesome-claude-skills, heilcheng/awesome-agent-skills, JackyST0/awesome-agent-skills, hesreallyhim/awesome-claude-code; add the `agent-skills` topic to the repo. | — |

## Skip (per the blueprint; re-check if in doubt)

- **Smithery**: hosted proxy reported shut down on 2026-10-31.
- **PulseMCP**: manual submissions reported paused since 2026-09-03; it ingests from the Official MCP Registry.
- **Any paid listing or fast-track**: mcp.so ($69), mcpservers.org ($39), MCP Market ($29), AIMCP ($9.90). The
  project budget is $0.
- **Google Connected Apps**: needs OAuth 2.1; this server is deliberately auth-free.
- **A2A agent cards** (`/.well-known/agent-card.json`): read-only lookup is an MCP tool, not a peer agent.
