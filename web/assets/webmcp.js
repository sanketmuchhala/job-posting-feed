// WebMCP progressive enhancement: lets an AI agent in the browser query this page's live data directly.
// Uses document.modelContext only (the older navigator-based entry point was removed). In browsers without
// WebMCP this file does nothing. Results are small (under 1,500 characters) and read from the same static
// files the page uses; nothing is sent anywhere.

import { decodeCompact } from "./js/compact.js";

const MAX_CHARS = 1500;
const NOTE = "Observed from public ATS snapshots; does not assert hiring intent.";

const cache = new Map();
async function load(path, signal) {
  if (!cache.has(path)) {
    cache.set(path, fetch(path, { signal }).then((r) => {
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return r.json();
    }).catch((e) => { cache.delete(path); throw e; }));
  }
  return cache.get(path);
}

function decode(doc) {
  return decodeCompact(doc).map((j) => ({
    id: j.id, company: j.company, title: j.title, category: j.category, work_model: j.work_model,
    seniority: j.seniority, visa: j.visa_sponsorship === true ? 1 : j.visa_sponsorship === false ? 0 : null,
    min_usd: j.min_usd, max_usd: j.max_usd, days_open: j.days_open, reposts: j.repost_count_90d,
    tier: j.staleness_tier, tags: j.stack_tags, location: j.location, url: j.apply_url,
  }));
}

/** Largest prefix of items whose JSON (with the envelope) stays under MAX_CHARS. */
export function capped(envelope, key, items) {
  const out = { ...envelope, [key]: [] };
  for (const item of items) {
    out[key].push(item);
    if (JSON.stringify(out).length > MAX_CHARS) {
      out[key].pop();
      out.truncated = true;
      break;
    }
  }
  return out;
}

const CATEGORIES = ["ai-ml", "backend", "frontend", "fullstack", "infra-devops", "security", "data", "mobile", "other"];

/** Every open role a search should see: the category's own file, or the full index, or (when the full index had
 * to leave roles out, meta.trimmed > 0) all category files together, which always hold every open role. */
async function searchIndex(category, signal) {
  if (category) {
    try {
      return decode(await load(`v1/index/${encodeURIComponent(category)}.json`, signal));
    } catch (e) {
      if (e && e.name === "AbortError") throw e;
    }
  }
  const full = await load("v1/index-compact.json", signal);
  if (category || !(full.meta && full.meta.trimmed > 0)) return decode(full);
  try {
    const parts = await Promise.all(CATEGORIES.map((c) => load(`v1/index/${c}.json`, signal)));
    return parts.flatMap(decode);
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    return decode(full);
  }
}

function aborted(signal) {
  if (signal && signal.aborted) throw new DOMException("Aborted", "AbortError");
}

export async function searchLive(input = {}, { signal } = {}) {
  aborted(signal);
  const jobs = await searchIndex(input.category, signal);
  aborted(signal);
  const words = String(input.q || "").toLowerCase().split(/\s+/).filter(Boolean).slice(0, 8);
  const limit = Math.min(10, Math.max(1, Number(input.limit) || 5));
  const hits = jobs.filter((j) => {
    if (input.category && j.category !== input.category) return false;
    if (input.work_model && j.work_model !== input.work_model) return false;
    if (input.visa_sponsorship === true && j.visa !== 1) return false;
    if (input.exclude_stalled !== false && j.tier === "evergreen_or_stalled") return false;
    const hay = `${j.title} ${j.company} ${j.location} ${j.tags.join(" ")}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  }).sort((a, b) => a.days_open - b.days_open);
  const rows = hits.slice(0, limit).map((j) => ({ company: j.company, title: j.title.slice(0, 80), mode: j.work_model,
    pay: j.min_usd ? `$${Math.round(j.min_usd / 1000)}k+` : null, days_open: j.days_open, url: j.url }));
  return capped({ total: hits.length, note: NOTE }, "jobs", rows);
}

export async function companyPulse(input = {}, { signal } = {}) {
  aborted(signal);
  const doc = await load("v1/companies.json", signal);
  aborted(signal);
  const slug = String(input.company_slug || "").toLowerCase();
  const c = (doc.companies || []).find((x) => x.company_slug.toLowerCase() === slug);
  if (!c) return { found: false, company_slug: slug, note: "Not a tracked employer. Try a slug like \"stripe\"." };
  return { found: true, company: c.company, open_roles: c.open_count, net_new_30d: c.velocity_30d,
    median_days_open: c.median_days_open, median_hours_to_close: c.median_time_to_close_hours,
    closed_sample_n: c.closed_sample_n, share_open_60d_plus: c.share_open_60d_plus, note: NOTE };
}

const ANNOTATIONS = { readOnlyHint: true, untrustedContentHint: true };

export const TOOLS = [
  {
    name: "jobsboard_search_live",
    description: "Search the live technology jobs shown on jobsboard.dev (employers' own ATS boards, updated " +
      "hourly). Filter by keywords, category, work model and visa sponsorship. Returns up to 10 roles with " +
      "direct employer apply URLs, freshest first, in under 1,500 characters.",
    inputSchema: {
      type: "object",
      properties: {
        q: { type: "string", maxLength: 200, description: "Keywords for title, company, location or stack, e.g. \"rust backend\"." },
        category: { type: "string", enum: ["ai-ml", "backend", "frontend", "fullstack", "infra-devops", "security",
          "data", "mobile", "other"], description: "Engineering category." },
        work_model: { type: "string", enum: ["remote", "hybrid", "onsite"], description: "Work arrangement." },
        visa_sponsorship: { type: "boolean", description: "true: only roles that explicitly sponsor visas." },
        exclude_stalled: { type: "boolean", default: true, description: "Skip roles open 60+ days or reposted 3+ times." },
        limit: { type: "integer", minimum: 1, maximum: 10, default: 5, description: "Number of roles, 1-10." },
      },
      additionalProperties: false,
    },
    outputSchema: {
      type: "object",
      properties: {
        total: { type: "integer" }, note: { type: "string" }, truncated: { type: "boolean" },
        jobs: { type: "array", items: { type: "object", properties: {
          company: { type: "string" }, title: { type: "string" }, mode: { type: ["string", "null"] },
          pay: { type: ["string", "null"] }, days_open: { type: "integer" }, url: { type: "string" } } } },
      },
      required: ["total", "jobs", "note"],
    },
    annotations: ANNOTATIONS,
    execute: searchLive,
  },
  {
    name: "jobsboard_get_company_pulse",
    description: "Observed hiring activity for one employer on jobsboard.dev: open roles, net new roles in 30 " +
      "days, median days open and median hours to close (with sample size). Observations of public ATS " +
      "snapshots, not statements about hiring intent.",
    inputSchema: {
      type: "object",
      properties: { company_slug: { type: "string", maxLength: 80, description: "Employer slug, e.g. \"stripe\"." } },
      required: ["company_slug"],
      additionalProperties: false,
    },
    outputSchema: {
      type: "object",
      properties: {
        found: { type: "boolean" }, company: { type: "string" }, open_roles: { type: "integer" },
        net_new_30d: { type: "integer" }, median_days_open: { type: ["number", "null"] },
        median_hours_to_close: { type: ["number", "null"] }, closed_sample_n: { type: "integer" },
        share_open_60d_plus: { type: "number" }, note: { type: "string" },
      },
      required: ["found", "note"],
    },
    annotations: ANNOTATIONS,
    execute: companyPulse,
  },
];

export function register(doc = globalThis.document, win = globalThis) {
  const mc = doc && doc.modelContext;
  if (!mc || typeof mc.registerTool !== "function") return null;
  const controller = new AbortController();
  for (const tool of TOOLS) {
    const { execute, ...meta } = tool;
    mc.registerTool({ ...meta, execute: (input, opts = {}) => execute(input, opts) }, { signal: controller.signal });
  }
  if (typeof mc.waitForToolsUntil === "function") {
    try { mc.waitForToolsUntil(Promise.resolve()); } catch { /* optional (Chrome 160+) */ }
  }
  win.addEventListener("pagehide", () => {
    controller.abort();
    if (typeof mc.unregisterTool === "function") for (const t of TOOLS) { try { mc.unregisterTool(t.name); } catch { /* gone */ } }
  }, { once: true });
  return controller;
}

if (typeof document !== "undefined") register(document, window);
