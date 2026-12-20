# Progress: agent-native jobsboard.dev build

Master prompt of 2026-12-20, phases 0–8. Each milestone is committed and pushed. Mapping and deliberate
differences from the blueprint: [docs/architecture-plan.md](docs/architecture-plan.md). Account steps
for the owner: [MANUAL_STEPS.md](MANUAL_STEPS.md).

| Phase | Milestone | Status | Verification | Commit |
|---|---|---|---|---|
| 0 | Audit, PROGRESS, MANUAL_STEPS, architecture plan | done | baseline: pytest 409 passed / 3 skipped; npm 39/39; ruff clean | 352818e |
| 1.1 | `data/companies.csv` roster + bootstrap/validate | in progress: tooling done, live bootstrap running | pytest 426 passed / 3 skipped; ruff clean; validate: 77 rows, 0 errors | 778f650 |
| 1.2 | Fetchers: ETag cache, Lever HTML guard, Recruitee, Pinpoint, HN | done | pytest 446 passed / 3 skipped; live smoke: HN 108, Recruitee 763, Pinpoint 805 records through the gate in 7 requests | 851a4e5 |
| 1.3 | Lineage, SimHash, repost ledger, staleness, stack/AI-tool tags | pending | | |
| 2.1 | Static artifacts: /v1, Markdown, CLI txt, Atom, badges | pending | | |
| 2.2 | Workflows: hourly ingest, PR company check, CI | pending | | |
| 3 | Discovery manifests, LICENSE, AGENTS.md, registry files | pending | | |
| 4.1 | Worker scaffold, routes, cache | pending | | |
| 4.2 | Stateless MCP server, 6 tools | pending | | |
| 4.3 | curl mode, Markdown negotiation, Worker tests, Cloudflare docs | pending | | |
| 5 | Frontend: badges, Atom links, WebMCP | pending | | |
| 6.1 | Weekly stats, 5 SVG charts, OG card | pending | | |
| 6.2 | Weekly receipts workflow, Parquet on `data` branch | pending | | |
| 7.1 | SKILL.md + symlinks | pending | | |
| 7.2 | Token-cost benchmark | pending | | |
| 8.1 | README + launch kit | pending | | |
| 8.2 | Full E2E verification | pending | | |

## Phase 0 log

- Read the blueprint (all 1,815 lines; 1,546–1,815 are citations and embedded images).
- `git status` clean on `main` at 84087d8; remote `origin` is `sanketmuchhala/jobboard`; one other remote
  branch (`codex/api-first`), already merged.
- Runtimes: Python 3.12 (uv 0.13.7), Node 26.13, npm 11.20, git 2.50, wrangler 4.159. Not installed
  locally: `rsvg-convert` (CI installs `librsvg2-bin`) and `duckdb` (not needed: SQLite + pyarrow).
- Commands: `uv run ruff check .`, `uv run pytest` (409 passed, 3 skipped: Postgres tests need
  `TEST_POSTGRES_URL`), `npm test` (39 passed).
