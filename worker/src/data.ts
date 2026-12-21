// The static data the Worker reads (written hourly by ingest/artifacts.py) and its decoded shapes.
import { loadStaticJson, type LoadOptions } from "./cache";

export const OBSERVATIONAL_NOTE =
  "days_open and repost_count_90d reflect public ATS snapshot observations only, not employer hiring intent.";
export const TIERS = ["fresh", "active", "extended", "evergreen_or_stalled"] as const;
export type Tier = (typeof TIERS)[number];

/** Format 1: one array per job (older exports). */
export interface CompactDocV1 {
  v: 1;
  generated_at: string;
  fields: string[];
  tiers: string[];
  companies: [string, string][];
  jobs: unknown[][];
  meta: { total_active: number; included: number; trimmed: number };
}

/** Format 2: columnar and dictionary-encoded, every open role (ingest/compact.py documents each column). */
export interface CompactDocV2 {
  v: 2;
  generated_at: string;
  n: number;
  tiers: string[];
  companies: [string, string, string, string[]][];
  runs: [number, number][];
  dict: { cat: string[]; wm: string[]; sen: string[]; tags: string[]; ai: string[]; loc: string[] };
  cols: {
    x: (number | string)[]; u: (number | string)[]; t: string[]; cat: number[]; wm: number[]; sen: number[];
    visa: number[]; lo: (number | null)[]; hi: (number | null)[]; d: number[]; r: number[]; fs: (number | null)[];
    h: (number | null)[]; tags: number[][]; ai: number[][]; loc: number[];
  };
  meta: { total_active: number; included: number; trimmed: number };
}

export type CompactDoc = CompactDocV1 | CompactDocV2;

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
  /** Position in the index: the tie-break that keeps result order (and so cursors) stable. */
  ord: number;
}

export interface Index {
  generatedAt: string;
  jobs: Job[];
  totalActive: number;
  trimmed: number;
}

const decoded = new WeakMap<object, Index>();

/** lineage.staleness in ingest/lineage.py: the tier is a function of days open and reposts. */
export function staleness(days: number, reposts: number): Tier {
  if (days <= 7 && reposts === 0) return "fresh";
  if (days <= 30 && reposts <= 1) return "active";
  if (days <= 60 && reposts <= 2) return "extended";
  return "evergreen_or_stalled";
}

const B64 = new Int8Array(128).fill(-1);
"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".split("").forEach((ch, i) => {
  B64[ch.charCodeAt(0)] = i;
});
const HEX = "0123456789abcdef";

/** 22 base64url characters (16 bytes) back to a lowercase, hyphenated UUID; table-driven, no atob. */
function b64uuid(s: string): string {
  let out = "";
  let acc = 0;
  let bits = 0;
  let nibbles = 0;
  for (let i = 0; i < s.length && nibbles < 32; i++) {
    acc = (acc << 6) | B64[s.charCodeAt(i)];
    bits += 6;
    while (bits >= 4 && nibbles < 32) {
      bits -= 4;
      out += HEX[(acc >> bits) & 15];
      nibbles++;
      if (nibbles === 8 || nibbles === 12 || nibbles === 16 || nibbles === 20) out += "-";
    }
    acc &= (1 << bits) - 1;
  }
  return out;
}

const DAY_MS = 86_400_000;

interface V2Context {
  doc: CompactDocV2;
  templates: string[][][];
  dateAt: (off: number) => string;
}

/**
 * One format-2 row. Numbers and dictionary strings are read eagerly; the id, the URL, the tag lists and the date
 * are built only when something reads them (a search reads them for its results, not for every role), which
 * keeps a cold decode of ~13,000 roles to a few milliseconds.
 */
class PackedJob implements Job {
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
  location: string;
  hours_since_first_seen: number | null;
  ord: number;
  #ctx: V2Context;
  #i: number;
  #ci: number;
  #num: number;
  #off: number | null;
  #id?: string;
  #ext?: string;
  #url?: string;
  #tags?: string[];
  #ai?: string[];

  constructor(ctx: V2Context, i: number, ci: number, num: number) {
    const { cols: c, dict: d, companies } = ctx.doc;
    this.#ctx = ctx;
    this.#i = i;
    this.#ci = ci;
    this.#num = num;
    this.ord = i;
    this.company_slug = companies[ci][0];
    this.company = companies[ci][1];
    this.title = c.t[i];
    this.category = c.cat[i] >= 0 ? d.cat[c.cat[i]] : "";
    this.work_model = c.wm[i] >= 0 ? d.wm[c.wm[i]] : null;
    this.seniority = c.sen[i] >= 0 ? d.sen[c.sen[i]] : null;
    const visa = c.visa[i];
    this.visa_sponsorship = visa === 1 ? true : visa === 0 ? false : null;
    this.min_usd = c.lo[i];
    this.max_usd = c.hi[i];
    this.days_open = c.d[i];
    this.repost_count_90d = c.r[i];
    this.staleness_tier = staleness(this.days_open, this.repost_count_90d);
    this.location = d.loc[c.loc[i]];
    const fs = c.fs[i];
    this.#off = fs === null ? null : fs + this.days_open;
    const h = c.h[i];
    this.hours_since_first_seen = this.#off === null || h === null ? null : h + 24 * this.#off;
  }

  #resolve(): void {
    const x = this.#ctx.doc.cols.x[this.#i];
    const prefix = this.#ctx.doc.companies[this.#ci][2];
    if (typeof x === "number") {
      this.#ext = String(this.#num);
      this.#id = prefix + this.#ext;
    } else if (x.startsWith("=")) {
      this.#id = x.slice(1);
      this.#ext = this.#id.split(":").slice(2).join(":");
    } else if (x.startsWith("~")) {
      this.#ext = b64uuid(x.slice(1));
      this.#id = prefix + this.#ext;
    } else {
      this.#ext = x;
      this.#id = prefix + x;
    }
  }

  get id(): string {
    if (this.#id === undefined) this.#resolve();
    return this.#id as string;
  }

  get apply_url(): string {
    if (this.#url === undefined) {
      const u = this.#ctx.doc.cols.u[this.#i];
      if (typeof u === "number") {
        if (this.#ext === undefined) this.#resolve();
        this.#url = this.#ctx.templates[this.#ci][u].join(this.#ext as string);
      } else {
        this.#url = u;
      }
    }
    return this.#url;
  }

  get stack_tags(): string[] {
    if (this.#tags === undefined) {
      const tags = this.#ctx.doc.dict.tags;
      this.#tags = this.#ctx.doc.cols.tags[this.#i].map((t) => tags[t]);
    }
    return this.#tags;
  }

  get ai_coding_tools(): string[] {
    if (this.#ai === undefined) {
      const ai = this.#ctx.doc.dict.ai;
      this.#ai = this.#ctx.doc.cols.ai[this.#i].map((t) => ai[t]);
    }
    return this.#ai;
  }

  get first_seen(): string {
    return this.#off === null ? "" : this.#ctx.dateAt(this.#off);
  }
}

/** A plain object of every Job field (for tests and anything that serialises whole jobs). */
export function plainJob(j: Job): Job {
  return { id: j.id, company_slug: j.company_slug, company: j.company, title: j.title, category: j.category,
    work_model: j.work_model, seniority: j.seniority, visa_sponsorship: j.visa_sponsorship, min_usd: j.min_usd,
    max_usd: j.max_usd, days_open: j.days_open, repost_count_90d: j.repost_count_90d,
    staleness_tier: j.staleness_tier, stack_tags: j.stack_tags, ai_coding_tools: j.ai_coding_tools,
    location: j.location, first_seen: j.first_seen, hours_since_first_seen: j.hours_since_first_seen,
    apply_url: j.apply_url, ord: j.ord };
}

function decodeV2(doc: CompactDocV2): Job[] {
  const today = Date.parse(`${doc.generated_at.slice(0, 10)}T00:00:00Z`);
  const dates = new Map<number, string>();
  const ctx: V2Context = {
    doc,
    templates: doc.companies.map((co) => co[3].map((t) => t.split("{x}"))),
    dateAt: (off: number) => {
      let v = dates.get(off);
      if (v === undefined) {
        v = new Date(today - off * DAY_MS).toISOString().slice(0, 10);
        dates.set(off, v);
      }
      return v;
    },
  };
  const xs = doc.cols.x;
  const jobs: Job[] = new Array(doc.n);
  let i = 0;
  for (const [ci, count] of doc.runs) {
    let last = 0;
    for (let k = 0; k < count; k++, i++) {
      const x = xs[i];
      if (typeof x === "number") last += x;
      jobs[i] = new PackedJob(ctx, i, ci, last);
    }
  }
  return jobs;
}

function decodeV1(doc: CompactDocV1): Job[] {
  const at = Object.fromEntries(doc.fields.map((f, i) => [f, i]));
  const tiers = doc.tiers?.length ? doc.tiers : [...TIERS];
  return doc.jobs.map((r, ord): Job => {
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
      ord,
    };
  });
}

export function decode(doc: CompactDoc): Index {
  const hit = decoded.get(doc);
  if (hit) return hit;
  const jobs = doc.v === 2 ? decodeV2(doc) : decodeV1(doc);
  const index = { generatedAt: doc.generated_at, jobs, totalActive: doc.meta?.total_active ?? jobs.length,
    trimmed: doc.meta?.trimmed ?? 0 };
  decoded.set(doc, index);
  return index;
}

/** The categories ingest/public.py assigns; each has v1/index/{category}.json (format 2, every open role). */
export const CATEGORIES = ["ai-ml", "backend", "frontend", "fullstack", "infra-devops", "mobile", "data", "security",
  "other"] as const;

/** Every open role in one category, from its own (smaller) index file. */
export async function loadCategory(category: string, opts: LoadOptions): Promise<Index> {
  return decode(await loadStaticJson<CompactDoc>(`/v1/index/${category}.json`, opts));
}

/**
 * The index a search should read: the category file when the search names a category (less to parse), else
 * v1/index-compact.json; if that file had to leave roles out (meta.trimmed > 0), the category files together,
 * which always hold every open role.
 */
export async function loadSearchIndex(opts: LoadOptions, category?: string | null): Promise<Index> {
  if (category) {
    try {
      return await loadCategory(category, opts);
    } catch {
      /* fall through to the full index (older exports have no category files) */
    }
  }
  const full = await loadIndex(opts);
  if (!full.trimmed || category) return full;
  try {
    const parts = await Promise.all(CATEGORIES.map((c) => loadCategory(c, opts).catch(() => null)));
    if (parts.some((p) => p === null)) return full;
    const jobs = parts.flatMap((p) => (p as Index).jobs);
    jobs.forEach((j, ord) => { j.ord = ord; }); // one order across the files (relative order within each kept)
    return { generatedAt: full.generatedAt, jobs, totalActive: jobs.length, trimmed: 0 };
  } catch {
    return full;
  }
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
