// The static data the Worker reads (written hourly by ingest/artifacts.py) and its decoded shapes.
import { loadStaticJson, type LoadOptions } from "./cache";

export const OBSERVATIONAL_NOTE =
  "days_open and repost_count_90d reflect public ATS snapshot observations only, not employer hiring intent.";
export const TIERS = ["fresh", "active", "extended", "evergreen_or_stalled"] as const;
export type Tier = (typeof TIERS)[number];

export interface CompactDoc {
  v: number;
  generated_at: string;
  fields: string[];
  tiers: string[];
  companies: [string, string][];
  jobs: unknown[][];
  meta: { total_active: number; included: number; trimmed: number };
}

export interface Job {
  id: string;
  company_slug: string;
  company: string;
  title: string;
  category: string;
  work_model: string | null;
  seniority: string | null;
  visa_sponsorship: boolean | null;
  min_usd: number | null;
  max_usd: number | null;
  days_open: number;
  repost_count_90d: number;
  staleness_tier: Tier;
  stack_tags: string[];
  ai_coding_tools: string[];
  location: string;
  first_seen: string;
  hours_since_first_seen: number | null;
  apply_url: string;
}

export interface Index {
  generatedAt: string;
  jobs: Job[];
  totalActive: number;
  trimmed: number;
}

const decoded = new WeakMap<object, Index>();

export function decode(doc: CompactDoc): Index {
  const hit = decoded.get(doc);
  if (hit) return hit;
  const at = Object.fromEntries(doc.fields.map((f, i) => [f, i]));
  const tiers = doc.tiers?.length ? doc.tiers : [...TIERS];
  const jobs = doc.jobs.map((r): Job => {
    const co = doc.companies[r[at.c] as number] ?? ["", ""];
    const visa = r[at.visa];
    return {
      id: r[at.id] as string,
      company_slug: co[0],
      company: co[1],
      title: r[at.t] as string,
      category: r[at.cat] as string,
      work_model: (r[at.wm] as string) ?? null,
      seniority: (r[at.sen] as string) ?? null,
      visa_sponsorship: visa === 1 ? true : visa === 0 ? false : null,
      min_usd: (r[at.min_usd] as number) ?? null,
      max_usd: (r[at.max_usd] as number) ?? null,
      days_open: (r[at.d] as number) ?? 0,
      repost_count_90d: (r[at.r] as number) ?? 0,
      staleness_tier: (tiers[r[at.tier] as number] ?? "active") as Tier,
      stack_tags: (r[at.tags] as string[]) ?? [],
      ai_coding_tools: (r[at.ai] as string[]) ?? [],
      location: (r[at.loc] as string) ?? "",
      first_seen: (r[at.fs] as string) ?? "",
      hours_since_first_seen: at.h === undefined ? null : ((r[at.h] as number) ?? null),
      apply_url: r[at.url] as string,
    };
  });
  const index = { generatedAt: doc.generated_at, jobs, totalActive: doc.meta?.total_active ?? jobs.length,
    trimmed: doc.meta?.trimmed ?? 0 };
  decoded.set(doc, index);
  return index;
}

export async function loadIndex(opts: LoadOptions): Promise<Index> {
  return decode(await loadStaticJson<CompactDoc>("/v1/index-compact.json", opts));
}

/** v1/jobs/{bb}/{hash}.json, the same path rule as ingest/public.py shard_path. */
export async function shardPath(canonicalId: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(canonicalId));
  const hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `/v1/jobs/${hex.slice(0, 2)}/${hex.slice(2, 18)}.json`;
}

export interface JobDetail {
  canonical_id: string;
  company: string;
  company_slug: string;
  title: string;
  apply_url: string;
  location: string;
  work_model: string | null;
  seniority: string | null;
  category: string;
  compensation: Record<string, unknown> | null;
  visa_sponsorship: boolean | null;
  stack_tags: string[];
  ai_coding_tools: string[];
  liveness: { status: string; first_seen_at: string | null; last_verified_at: string | null; days_open: number;
    repost_count_90d: number; staleness_tier: string };
  description_markdown: string;
  lineage_history: { canonical_id: string; first_seen_at: string; status: string; closed_at: string | null }[];
}

export async function loadJob(canonicalId: string, opts: LoadOptions): Promise<JobDetail> {
  return loadStaticJson<JobDetail>(await shardPath(canonicalId), opts);
}

export interface CompanyStats {
  company_slug: string;
  company: string;
  sector: string;
  ats_provider: string;
  open_count: number;
  velocity_7d: number;
  velocity_30d: number;
  median_days_open: number | null;
  median_time_to_close_hours: number | null;
  closed_sample_n: number;
  share_open_60d_plus: number;
  repost_count_90d: number;
  direct_ats_ratio: number;
}

export async function loadCompanies(opts: LoadOptions): Promise<CompanyStats[]> {
  const doc = await loadStaticJson<{ companies: CompanyStats[] }>("/v1/companies.json", opts);
  return doc.companies ?? [];
}
