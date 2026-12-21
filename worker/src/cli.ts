// /ai /h1b /remote /fresh /backend: one URL, three audiences.
//   terminals (curl, wget, HTTPie, xh, PowerShell...) or ?format=ansi|txt  -> 92-column table
//   Accept: text/markdown or ?format=md                                    -> Markdown table
//   ?format=json                                                           -> JSON
//   browsers                                                               -> 302 to the board, pre-filtered
// Flags: ?fresh=24h|7d|30d  ?remote=1  ?h1b=1  ?q=word  ?limit=1..50  ?no-color=1
import { etagFor, notModified } from "./cache";
import { type Index, type Job, loadSearchIndex, OBSERVATIONAL_NOTE, plainJob } from "./data";
import { CORS, type Env, options } from "./index";

export const CLI_ROUTES = new Set(["ai", "h1b", "remote", "fresh", "backend"]);
const CLI_UA = /^(curl|wget|httpie|xh|curlie|powershell|lwp-request)|windowspowershell\//i;
const SITE = "https://jobsboard.dev";
const WIDTH = 92;
const DEFAULT_LIMIT = 25;
const VARY = "Accept, User-Agent";
const TITLES: Record<string, string> = {
  ai: "AI & ML engineering roles",
  h1b: "Roles that explicitly offer visa sponsorship",
  remote: "Remote technology roles",
  fresh: "First seen in the last 24 hours (no reposts)",
  backend: "Backend engineering roles",
};
const FRESH_HOURS: Record<string, number> = { "24h": 24, "7d": 168, "30d": 720 };

export type Format = "ansi" | "txt" | "md" | "json" | "redirect";

export function chooseFormat(request: Request, url: URL): Format {
  const f = url.searchParams.get("format")?.toLowerCase();
  if (f === "ansi" || f === "txt" || f === "md" || f === "json") return f;
  if ((request.headers.get("accept") || "").includes("text/markdown")) return "md";
  if (CLI_UA.test(request.headers.get("user-agent") || "")) return "ansi";
  return "redirect";
}

export interface Selection {
  jobs: Job[];
  total: number;
  label: string;
}

export function select(index: Index, route: string, params: URLSearchParams): Selection {
  const limit = Math.min(50, Math.max(1, Number.parseInt(params.get("limit") || "", 10) || DEFAULT_LIMIT));
  const freshKey = params.get("fresh") || (route === "fresh" ? "24h" : "");
  const hours = FRESH_HOURS[freshKey];
  const q = (params.get("q") || "").toLowerCase().split(/\s+/).filter(Boolean);
  const hits = index.jobs.filter((j) => {
    if (route === "ai" && j.category !== "ai-ml") return false;
    if (route === "backend" && j.category !== "backend") return false;
    if ((route === "remote" || params.get("remote") === "1") && j.work_model !== "remote") return false;
    if ((route === "h1b" || params.get("h1b") === "1") && j.visa_sponsorship !== true) return false;
    if (hours) {
      const h = j.hours_since_first_seen ?? j.days_open * 24;
      if (h >= hours || j.repost_count_90d > 0) return false;
    } else if (j.days_open > 30 || j.repost_count_90d > 1) {
      return false; // fresh and active only: the stalled/recycled tail stays on the board and in /v1
    }
    if (q.length) {
      const hay = `${j.title} ${j.company} ${j.location} ${j.stack_tags.join(" ")}`.toLowerCase();
      if (!q.every((w) => hay.includes(w))) return false;
    }
    return true;
  }).sort((a, b) => a.days_open - b.days_open ||
    (a.hours_since_first_seen ?? 0) - (b.hours_since_first_seen ?? 0) || (a.company < b.company ? -1 : 1));
  const bits = [TITLES[route]];
  if (hours && route !== "fresh") bits.push(`first seen within ${freshKey}`);
  if (params.get("remote") === "1" && route !== "remote") bits.push("remote");
  if (params.get("h1b") === "1" && route !== "h1b") bits.push("visa sponsorship");
  if (q.length) bits.push(`matching "${q.join(" ")}"`);
  return { jobs: hits.slice(0, limit), total: hits.length, label: bits.join(" · ") };
}

function fit(s: string, n: number): string {
  const chars = [...s];
  return chars.length > n ? `${chars.slice(0, n - 1).join("")}…` : s + " ".repeat(n - chars.length);
}

function money(j: Job): string {
  if (j.min_usd == null && j.max_usd == null) return "";
  const k = (v: number) => `$${Math.round(v / 1000)}k`;
  return j.min_usd != null && j.max_usd != null && j.max_usd !== j.min_usd ? `${k(j.min_usd)}-${k(j.max_usd)}`
    : k((j.min_usd ?? j.max_usd) as number);
}

export function wrap(text: string, width: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    if (line && line.length + 1 + word.length > width) {
      lines.push(line);
      line = word;
    } else {
      line = line ? `${line} ${word}` : word;
    }
  }
  if (line) lines.push(line);
  return lines;
}

const age = (j: Job) => (j.days_open === 0 ? `${j.hours_since_first_seen ?? 0}h` : `${j.days_open}d`);

/** 92-column table. color: ANSI colours + OSC-8 hyperlinks; otherwise plain text with URLs on their own line. */
export function renderTable(sel: Selection, snapshot: string, color: boolean): string {
  const c = (code: string, t: string) => (color ? `\x1b[${code}m${t}\x1b[0m` : t);
  const link = (url: string, text: string) => (color ? `\x1b]8;;${url}\x1b\\${text}\x1b]8;;\x1b\\` : text);
  const rule = "─".repeat(WIDTH);
  const head = `jobsboard.dev · ${sel.label} · ${sel.total} direct-ATS roles · 0 login walls`;
  const out = [c("1;37", fit(head, WIDTH).trimEnd()), c("2", `updated ${snapshot}`), rule,
    c("2", `${fit("COMPANY", 16)} ${fit("ROLE", 36)} ${fit("MODE", 7)} ${fit("PAY (USD)", 12)} ${fit("OPEN", 5)} APPLY`)];
  for (const j of sel.jobs) {
    const opened = j.days_open <= 1 ? c("32", fit(age(j), 5)) : fit(age(j), 5);
    const row = `${c("1;36", fit(j.company, 16))} ${fit(j.title, 36)} ${c("33", fit(j.work_model || "-", 7))} ` +
      `${fit(money(j), 12)} ${opened} `;
    if (color) out.push(row + link(j.apply_url, c("4;34", "apply ↗")));
    else out.push(`${row.trimEnd()}\n${" ".repeat(17)}${j.apply_url}`);
  }
  if (!sel.jobs.length) out.push("(no matching roles in this snapshot)");
  out.push(rule, c("2", `MCP: claude mcp add --transport http jobsboard ${SITE}/mcp`),
    c("2", `JSON: ${SITE}/v1/jobs.json`),
    c("2", "Flags: ?fresh=24h|7d|30d ?remote=1 ?h1b=1 ?q=word ?limit=1..50 ?no-color=1"),
    ...wrap(OBSERVATIONAL_NOTE, WIDTH).map((l) => c("2", l)));
  return `${out.join("\n")}\n`;
}

const cell = (s: string) => s.replace(/\|/g, "/").replace(/\s+/g, " ").trim();

export function renderMarkdown(sel: Selection, snapshot: string, route: string): string {
  const lines = ["---", `source: ${SITE}/${route}`, `generated_at: ${snapshot}`, `total_matching: ${sel.total}`,
    `returned: ${sel.jobs.length}`, `mcp_endpoint: ${SITE}/mcp`, `json_endpoint: ${SITE}/v1/jobs.json`,
    `observational_note: ${OBSERVATIONAL_NOTE}`, "---", "", `# ${sel.label}`, "",
    "| Company | Role | Location / Mode | Comp (USD) | Open | Reposts (90d) | Direct ATS Apply |",
    "| :---- | :---- | :---- | :---- | :---- | :---- | :---- |"];
  for (const j of sel.jobs) {
    const where = [cell(j.location).slice(0, 40), j.work_model ?? ""].filter(Boolean).join(" / ");
    lines.push(`| ${cell(j.company)} | ${cell(j.title)} | ${where} | ${money(j)} | ${age(j)} | ${j.repost_count_90d} | ` +
      `${j.apply_url} |`);
  }
  if (!sel.jobs.length) lines.push("| (no matching roles in this snapshot) | | | | | | |");
  return `${lines.join("\n")}\n`;
}

export async function handleCli(request: Request, env: Env, ctx: ExecutionContext, route: string): Promise<Response> {
  const url = new URL(request.url);
  const format = chooseFormat(request, url);
  if (format === "redirect") {
    return new Response(null, { status: 302, headers: { location: `${SITE}/?tag=${route}`, vary: VARY,
      "cache-control": "public, max-age=3600" } });
  }
  const category = route === "ai" ? "ai-ml" : route === "backend" ? "backend" : null;
  const index = await loadSearchIndex(options(env, ctx), category);
  const sel = select(index, route, url.searchParams);
  let body: string;
  let type: string;
  if (format === "md") {
    body = renderMarkdown(sel, index.generatedAt, route);
    type = "text/markdown; charset=utf-8";
  } else if (format === "json") {
    body = JSON.stringify({ label: sel.label, total_matching: sel.total, returned: sel.jobs.length,
      snapshot_ts: index.generatedAt, observational_note: OBSERVATIONAL_NOTE,
      jobs: sel.jobs.map((j) => { const { ord: _ord, ...rest } = plainJob(j); return rest; }) });
    type = "application/json; charset=utf-8";
  } else {
    const color = format === "ansi" && url.searchParams.get("no-color") !== "1";
    body = renderTable(sel, index.generatedAt, color);
    type = "text/plain; charset=utf-8";
  }
  const headers = { ...CORS, "content-type": type, vary: VARY, "cache-control": "public, max-age=300" };
  const etag = await etagFor(body);
  return notModified(request, etag, headers) ?? new Response(body, { headers: { ...headers, etag } });
}
