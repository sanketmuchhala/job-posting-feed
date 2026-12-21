// The six read-only MCP tools. All data comes from the static files ingest/artifacts.py writes hourly; nothing
// here calls an employer, an ATS, or any third party.
import { z } from "zod";
import type { LoadOptions } from "./cache";
import {
  CATEGORIES, type CompanyStats, type Index, type Job, loadCompanies, loadJob, loadSearchIndex, OBSERVATIONAL_NOTE,
} from "./data";

export { CATEGORIES };
export const WORK_MODELS = ["remote", "hybrid", "onsite"] as const;
export const SENIORITIES = ["intern", "new_grad", "junior", "mid", "senior", "staff", "principal", "manager",
  "director"] as const;
const SITE = "https://jobsboard.dev";

// ---------- shared schemas ----------
const jobSummary = z.object({
  canonical_id: z.string().describe("Stable id: {ats_provider}:{company_slug}:{ats_job_id}. Pass to get_job."),
  company: z.string(),
  company_slug: z.string(),
  title: z.string(),
  category: z.string(),
  work_model: z.string().nullable(),
  seniority: z.string().nullable(),
  location: z.string(),
  visa_sponsorship: z.boolean().nullable().describe("true: explicitly sponsors; false: explicitly does not; null: not stated."),
  min_usd: z.number().nullable().describe("Stated annual minimum in USD, when the posting gives one."),
  max_usd: z.number().nullable(),
  days_open: z.number().int(),
  repost_count_90d: z.number().int(),
  staleness_tier: z.string(),
  stack_tags: z.array(z.string()),
  first_seen: z.string().describe("Date first observed (YYYY-MM-DD, UTC)."),
  apply_url: z.string().describe("The employer's own ATS or careers URL. Never an aggregator."),
});
type JobSummary = z.infer<typeof jobSummary>;

const listOutput = z.object({
  jobs: z.array(jobSummary),
  total_matching: z.number().int(),
  returned: z.number().int(),
  next_cursor: z.string().nullable().describe("Pass as cursor to get the next page; null when there is none."),
  snapshot_ts: z.string().describe("When the underlying data snapshot was generated (UTC)."),
  observational_note: z.string(),
});

const filterFields = {
  category: z.enum(CATEGORIES).optional().describe("Engineering category, e.g. \"ai-ml\" or \"backend\"."),
  work_model: z.enum(WORK_MODELS).optional().describe("remote, hybrid or onsite. Omit for any."),
  seniority: z.enum(SENIORITIES).optional().describe("Level from the title, e.g. \"senior\" or \"new_grad\"."),
  visa_sponsorship: z.boolean().optional()
    .describe("true: only roles that explicitly sponsor visas. false: only roles that explicitly do not."),
};

// ---------- tool inputs ----------
export const searchJobsInput = z.object({
  q: z.string().max(200).optional()
    .describe("Keywords matched against title, company, location and stack tags; all words must match. Example: \"rust distributed\"."),
  ...filterFields,
  min_salary_usd: z.number().int().min(0).max(2_000_000).optional()
    .describe("Only roles whose stated USD annual range reaches at least this amount. Example: 180000."),
  stack_tag: z.string().max(40).optional().describe("One technology tag, e.g. \"kubernetes\", \"pytorch\", \"golang\"."),
  exclude_stalled: z.boolean().default(true)
    .describe("Default true: leave out roles observed open >60 days or reposted >=3 times in 90 days."),
  updated_since: z.string().max(40).optional()
    .describe("ISO-8601 UTC date or time; only roles first seen on or after that day. For delta sync. Example: \"2027-01-01\"."),
  limit: z.number().int().min(1).max(25).default(10).describe("Results per page, 1-25 (default 10)."),
  cursor: z.string().max(200).optional().describe("Opaque next_cursor from a previous call with the same filters."),
});

export const getJobInput = z.object({
  canonical_id: z.string().min(5).max(300)
    .describe("canonical_id from search_jobs or list_fresh_jobs, e.g. \"ashby:linear:9f82c1\"."),
});

export const listFreshInput = z.object({
  hours: z.number().int().min(1).max(72).default(24).describe("Look-back window in hours, 1-72 (default 24)."),
  include_reposts: z.boolean().default(false)
    .describe("Default false: only roles with no equivalent posting in the last 90 days."),
  ...filterFields,
  limit: z.number().int().min(1).max(25).default(10).describe("Maximum results, 1-25 (default 10)."),
});

export const companyStatsInput = z.object({
  company_slug: z.string().max(80).optional()
    .describe("One employer's slug, e.g. \"stripe\". Omit to get a ranked list."),
  sort_by: z.enum(["open_count", "velocity_30d", "median_days_open"]).default("open_count")
    .describe("Ranking for the list: open_count (default), velocity_30d (net new roles), median_days_open."),
  limit: z.number().int().min(1).max(25).default(10).describe("Companies in the ranked list, 1-25 (default 10)."),
});

export const searchInput = z.object({
  query: z.string().min(1).max(200).describe("Natural-language or keyword query, e.g. \"remote rust backend\"."),
});

export const fetchInput = z.object({
  id: z.string().min(5).max(300).describe("A result id returned by search (a canonical_id)."),
});

// ---------- tool outputs ----------
const companyOut = z.object({
  company_slug: z.string(), company: z.string(), sector: z.string(), ats_provider: z.string(),
  open_count: z.number(), velocity_7d: z.number(), velocity_30d: z.number(),
  median_days_open: z.number().nullable(),
  median_time_to_close_hours: z.number().nullable().describe("Median observed hours from first seen to removal."),
  closed_sample_n: z.number().describe("Number of closed postings behind median_time_to_close_hours."),
  share_open_60d_plus: z.number(), repost_count_90d: z.number(), direct_ats_ratio: z.number(),
});

export const OUTPUTS = {
  search_jobs: listOutput,
  list_fresh_jobs: listOutput,
  get_job: z.object({
    canonical_id: z.string(), company: z.string(), title: z.string(), apply_url: z.string(),
    location: z.string(), work_model: z.string().nullable(), seniority: z.string().nullable(), category: z.string(),
    compensation: z.record(z.string(), z.unknown()).nullable(),
    visa_sponsorship: z.boolean().nullable(), stack_tags: z.array(z.string()), ai_coding_tools: z.array(z.string()),
    liveness: z.record(z.string(), z.unknown()),
    description_markdown: z.string().describe("Up to 4,000 characters, legal boilerplate removed."),
    lineage_history: z.array(z.record(z.string(), z.unknown()))
      .describe("Earlier and current postings of the same role at this employer and location."),
    observational_note: z.string(),
  }),
  get_company_ghost_stats: z.object({
    companies: z.array(companyOut), snapshot_ts: z.string(), observational_note: z.string(),
  }),
  search: z.object({
    results: z.array(z.object({ id: z.string(), title: z.string(), url: z.string(), snippet: z.string() })),
  }),
  fetch: z.object({
    id: z.string(), title: z.string(), text: z.string(), url: z.string(),
    metadata: z.record(z.string(), z.unknown()),
  }),
};

export type ToolName = keyof typeof OUTPUTS;
const ANNOTATIONS = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false };

interface ToolDef {
  name: ToolName;
  title: string;
  description: string;
  input: z.ZodObject;
}

export const TOOLS: ToolDef[] = [
  {
    name: "search_jobs",
    title: "Search live tech jobs",
    description: "Search active technology roles from employers' own public ATS boards (Greenhouse, Lever, Ashby, " +
      "Workday and more), refreshed hourly. Filter by keywords, category, work model, seniority, visa sponsorship, " +
      "minimum USD salary and a stack tag; page with cursor. Returns summaries with direct employer apply URLs. " +
      "Use list_fresh_jobs for only-new roles, get_job for one role's full description.",
    input: searchJobsInput,
  },
  {
    name: "get_job",
    title: "Get one job",
    description: "Full detail for one role by canonical_id (from search_jobs, list_fresh_jobs or search): Markdown " +
      "job description (up to 4,000 characters), the employer's apply URL, stated compensation, visa sponsorship, " +
      "stack tags, and the observed posting history of the same role over 90 days.",
    input: getJobInput,
  },
  {
    name: "list_fresh_jobs",
    title: "List fresh jobs",
    description: "Roles first observed in the last N hours (default 24, max 72), excluding reposts of a role seen " +
      "in the last 90 days unless include_reposts is true. Newest first. Use this to monitor new openings; use " +
      "search_jobs for keyword or salary filters.",
    input: listFreshInput,
  },
  {
    name: "get_company_ghost_stats",
    title: "Employer hiring observations",
    description: "Observational statistics from public ATS snapshots for one employer (company_slug) or a ranked " +
      "list: open roles, net new roles in 7 and 30 days, median days open, median observed hours to close (with " +
      "sample size n), share open over 60 days, and roles with reposts. Describes what was visible, not hiring " +
      "intent: long-open roles are often evergreen or multi-headcount.",
    input: companyStatsInput,
  },
  {
    name: "search",
    title: "Search (deep research)",
    description: "Deep-research search interface over the same data as search_jobs: returns results with id, " +
      "title, the employer's apply url and a snippet. Pass an id to fetch for the full text.",
    input: searchInput,
  },
  {
    name: "fetch",
    title: "Fetch (deep research)",
    description: "Deep-research fetch interface: full text of one role by the id from search (same data as " +
      "get_job): title, Markdown description, apply url and metadata.",
    input: fetchInput,
  },
];

function jsonSchema(schema: z.ZodType, io: "input" | "output"): Record<string, unknown> {
  const out = z.toJSONSchema(schema, { io, target: "draft-2020-12" }) as Record<string, unknown>;
  delete out.$schema;
  return out;
}

export function listTools(): Record<string, unknown>[] {
  return TOOLS.map((t) => ({
    name: t.name,
    title: t.title,
    description: t.description,
    inputSchema: jsonSchema(t.input, "input"),
    outputSchema: jsonSchema(OUTPUTS[t.name], "output"),
    annotations: { title: t.title, ...ANNOTATIONS },
  }));
}

// ---------- execution ----------
export class ToolError extends Error {}

function summary(j: Job): JobSummary {
  return {
    canonical_id: j.id, company: j.company, company_slug: j.company_slug, title: j.title, category: j.category,
    work_model: j.work_model, seniority: j.seniority, location: j.location, visa_sponsorship: j.visa_sponsorship,
    min_usd: j.min_usd, max_usd: j.max_usd, days_open: j.days_open, repost_count_90d: j.repost_count_90d,
    staleness_tier: j.staleness_tier, stack_tags: j.stack_tags, first_seen: j.first_seen, apply_url: j.apply_url,
  };
}

function money(j: { min_usd: number | null; max_usd: number | null }): string {
  const k = (v: number) => `$${Math.round(v / 1000)}k`;
  if (j.min_usd == null && j.max_usd == null) return "";
  if (j.min_usd != null && j.max_usd != null && j.max_usd !== j.min_usd) return `${k(j.min_usd)}-${k(j.max_usd)}`;
  return k((j.min_usd ?? j.max_usd) as number);
}

export function jobLine(j: JobSummary, n: number): string {
  const bits = [j.location, j.work_model, money(j), `${j.days_open}d open`,
    j.repost_count_90d ? `${j.repost_count_90d} repost(s) in 90d` : ""].filter(Boolean);
  return `${n}. ${j.company}: ${j.title} (${bits.join(", ")})\n   ${j.apply_url}  [${j.canonical_id}]`;
}

function words(s: string): string[] {
  return s.toLowerCase().split(/[^a-z0-9+#.]+/).filter(Boolean);
}

const isWordChar = (c: number) =>
  (c >= 97 && c <= 122) || (c >= 48 && c <= 57) || c === 43 /* + */ || c === 35 /* # */ || c === 46; /* . */

/** True when `term` (one of words()) is one of words(text); `text` is already lower-case. No allocation. */
export function hasWord(text: string, term: string): boolean {
  for (let at = text.indexOf(term); at !== -1; at = text.indexOf(term, at + 1)) {
    const end = at + term.length;
    if ((at === 0 || !isWordChar(text.charCodeAt(at - 1))) && (end === text.length || !isWordChar(text.charCodeAt(end)))) {
      return true;
    }
  }
  return false;
}

function matches(j: Job, f: z.infer<typeof searchJobsInput> | z.infer<typeof listFreshInput>): boolean {
  if (f.category && j.category !== f.category) return false;
  if (f.work_model && j.work_model !== f.work_model) return false;
  if (f.seniority && j.seniority !== f.seniority) return false;
  if (f.visa_sponsorship !== undefined && j.visa_sponsorship !== f.visa_sponsorship) return false;
  return true;
}

function sinceDate(value: string): string {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) throw new ToolError(`updated_since must be an ISO-8601 date or time, got "${value}"`);
  return d.toISOString().slice(0, 10);
}

interface CursorState { o: number; s: string; f: string }

function filterKey(f: Record<string, unknown>): string {
  const { cursor: _c, limit: _l, ...rest } = f;
  return JSON.stringify(Object.keys(rest).sort().map((k) => [k, rest[k]]));
}

function encodeCursor(c: CursorState): string {
  return btoa(JSON.stringify(c)).replace(/=+$/, "");
}

function decodeCursor(raw: string, snapshot: string, key: string): number {
  let c: CursorState;
  try {
    c = JSON.parse(atob(raw));
  } catch {
    throw new ToolError("cursor is not valid; start again without it");
  }
  if (c.f !== key) throw new ToolError("cursor belongs to a different set of filters; start again without it");
  if (c.s !== snapshot) throw new ToolError("the data was refreshed since this cursor was issued; start again without it");
  return c.o;
}

const byFreshness = (a: Job, b: Job) =>
  a.days_open - b.days_open || (a.hours_since_first_seen ?? 0) - (b.hours_since_first_seen ?? 0) ||
  a.ord - b.ord;

export function searchJobs(index: Index, f: z.infer<typeof searchJobsInput>) {
  const terms = f.q ? words(f.q) : [];
  const since = f.updated_since ? sinceDate(f.updated_since) : null;
  const tag = f.stack_tag?.toLowerCase();
  const hits = index.jobs.filter((j) => {
    if (!matches(j, f)) return false;
    if (f.exclude_stalled && j.staleness_tier === "evergreen_or_stalled") return false;
    if (f.min_salary_usd !== undefined && (j.max_usd ?? j.min_usd ?? -1) < f.min_salary_usd) return false;
    if (tag && !j.stack_tags.includes(tag)) return false;
    if (since && j.first_seen < since) return false;
    if (terms.length) {
      const lower = `${j.title} ${j.company} ${j.location} ${j.stack_tags.join(" ")}`.toLowerCase();
      if (!terms.every((t) => hasWord(lower, t))) return false;
    }
    return true;
  }).sort(byFreshness);
  const key = filterKey(f);
  const offset = f.cursor ? decodeCursor(f.cursor, index.generatedAt, key) : 0;
  const page = hits.slice(offset, offset + f.limit).map(summary);
  const next = offset + f.limit < hits.length ? encodeCursor({ o: offset + f.limit, s: index.generatedAt, f: key }) : null;
  return { jobs: page, total_matching: hits.length, returned: page.length, next_cursor: next,
    snapshot_ts: index.generatedAt, observational_note: OBSERVATIONAL_NOTE };
}

export function listFresh(index: Index, f: z.infer<typeof listFreshInput>) {
  const hits = index.jobs.filter((j) => {
    if (!matches(j, f)) return false;
    if (!f.include_reposts && j.repost_count_90d > 0) return false;
    const h = j.hours_since_first_seen ?? j.days_open * 24;
    return h < f.hours;
  }).sort(byFreshness);
  const page = hits.slice(0, f.limit).map(summary);
  return { jobs: page, total_matching: hits.length, returned: page.length, next_cursor: null,
    snapshot_ts: index.generatedAt, observational_note: OBSERVATIONAL_NOTE };
}

export function companyStats(all: CompanyStats[], snapshot: string, f: z.infer<typeof companyStatsInput>) {
  let rows: CompanyStats[];
  if (f.company_slug) {
    const slug = f.company_slug.toLowerCase();
    rows = all.filter((c) => c.company_slug.toLowerCase() === slug);
    if (!rows.length) throw new ToolError(`no tracked employer with company_slug "${f.company_slug}"`);
  } else {
    const key = f.sort_by;
    rows = [...all].sort((a, b) => ((b[key] ?? -Infinity) as number) - ((a[key] ?? -Infinity) as number) ||
      (a.company_slug < b.company_slug ? -1 : 1)).slice(0, f.limit);
  }
  const pick = (c: CompanyStats) => ({
    company_slug: c.company_slug, company: c.company, sector: c.sector, ats_provider: c.ats_provider,
    open_count: c.open_count, velocity_7d: c.velocity_7d, velocity_30d: c.velocity_30d,
    median_days_open: c.median_days_open, median_time_to_close_hours: c.median_time_to_close_hours,
    closed_sample_n: c.closed_sample_n, share_open_60d_plus: c.share_open_60d_plus,
    repost_count_90d: c.repost_count_90d, direct_ats_ratio: c.direct_ats_ratio,
  });
  return { companies: rows.map(pick), snapshot_ts: snapshot, observational_note: OBSERVATIONAL_NOTE };
}

async function job(id: string, opts: LoadOptions) {
  try {
    return await loadJob(id, opts);
  } catch {
    throw new ToolError(`no active job with canonical_id "${id}" (it may have closed; search again)`);
  }
}

export interface ToolResult {
  content: { type: "text"; text: string }[];
  structuredContent: Record<string, unknown>;
  isError?: boolean;
}

function result(text: string, structured: Record<string, unknown>): ToolResult {
  return { content: [{ type: "text", text }], structuredContent: structured };
}

function listText(heading: string, out: ReturnType<typeof searchJobs>): string {
  const lines = out.jobs.map((j, i) => jobLine(j, i + 1));
  const more = out.next_cursor ? `\nMore results: call again with cursor="${out.next_cursor}".` : "";
  return `${heading}: ${out.total_matching} matching, showing ${out.returned} (snapshot ${out.snapshot_ts}).\n` +
    `${lines.join("\n") || "No matching roles."}${more}\nNote: ${OBSERVATIONAL_NOTE}`;
}

export async function callTool(name: string, args: unknown, opts: LoadOptions): Promise<ToolResult> {
  const def = TOOLS.find((t) => t.name === name);
  if (!def) throw new ToolError(`unknown tool "${name}"`);
  const parsed = def.input.safeParse(args ?? {});
  if (!parsed.success) {
    const why = parsed.error.issues.map((i) => `${i.path.join(".") || "arguments"}: ${i.message}`).join("; ");
    throw new ToolError(`invalid arguments for ${name}: ${why}`);
  }
  const a = parsed.data as Record<string, unknown>;
  switch (def.name) {
    case "search_jobs": {
      const f = a as z.infer<typeof searchJobsInput>;
      const out = searchJobs(await loadSearchIndex(opts, f.category), f);
      return result(listText("Live roles", out), out);
    }
    case "list_fresh_jobs": {
      const f = a as z.infer<typeof listFreshInput>;
      const out = listFresh(await loadSearchIndex(opts, f.category), f);
      return result(listText(`Roles first seen in the last ${f.hours} h`, out), out);
    }
    case "get_job": {
      const d = await job((a as { canonical_id: string }).canonical_id, opts);
      const out = {
        canonical_id: d.canonical_id, company: d.company, title: d.title, apply_url: d.apply_url,
        location: d.location, work_model: d.work_model, seniority: d.seniority, category: d.category,
        compensation: d.compensation, visa_sponsorship: d.visa_sponsorship, stack_tags: d.stack_tags,
        ai_coding_tools: d.ai_coding_tools ?? [], liveness: d.liveness,
        description_markdown: d.description_markdown, lineage_history: d.lineage_history ?? [],
        observational_note: OBSERVATIONAL_NOTE,
      };
      const text = `# ${d.title} at ${d.company}\nApply: ${d.apply_url}\n${d.location || ""} · ` +
        `${d.liveness.days_open} days open · ${d.liveness.repost_count_90d} repost(s) in 90 days\n\n` +
        `${d.description_markdown}\n\nNote: ${OBSERVATIONAL_NOTE}`;
      return result(text, out);
    }
    case "get_company_ghost_stats": {
      const [companies, index] = await Promise.all([loadCompanies(opts), loadSearchIndex(opts)]);
      const out = companyStats(companies, index.generatedAt, a as z.infer<typeof companyStatsInput>);
      const lines = out.companies.map((c, i) => `${i + 1}. ${c.company}: ${c.open_count} open, ` +
        `${c.velocity_30d >= 0 ? "+" : ""}${c.velocity_30d} net in 30d, median ${c.median_days_open ?? "n/a"} days open, ` +
        `median ${c.median_time_to_close_hours ?? "n/a"} h to close (n=${c.closed_sample_n})`);
      return result(`${lines.join("\n")}\nNote: ${OBSERVATIONAL_NOTE}`, out);
    }
    case "search": {
      const out = searchJobs(await loadSearchIndex(opts), searchJobsInput.parse({ q: (a as { query: string }).query,
        limit: 10, exclude_stalled: true }));
      let jobs = out.jobs;
      if (!jobs.length) {
        // Free-text deep-research queries rarely match every word: fall back to any-word matching.
        const terms = words((a as { query: string }).query);
        const index = await loadSearchIndex(opts);
        jobs = index.jobs.filter((j) => j.staleness_tier !== "evergreen_or_stalled" &&
          terms.some((t) => words(`${j.title} ${j.company} ${j.stack_tags.join(" ")}`).includes(t)))
          .sort(byFreshness).slice(0, 10).map(summary);
      }
      const results = jobs.map((j) => ({ id: j.canonical_id, title: `${j.company}: ${j.title}`, url: j.apply_url,
        snippet: [j.location, j.work_model, money(j), `${j.days_open}d open`].filter(Boolean).join(" · ") }));
      return result(JSON.stringify({ results }), { results });
    }
    case "fetch": {
      const d = await job((a as { id: string }).id, opts);
      const out = { id: d.canonical_id, title: `${d.company}: ${d.title}`, text: d.description_markdown,
        url: d.apply_url, metadata: { company: d.company, location: d.location, work_model: d.work_model,
          seniority: d.seniority, compensation: d.compensation, visa_sponsorship: d.visa_sponsorship,
          liveness: d.liveness, source: `${SITE}/v1/jobs.json`, observational_note: OBSERVATIONAL_NOTE } };
      return result(JSON.stringify(out), out);
    }
  }
  throw new ToolError(`unknown tool "${name}"`);
}
