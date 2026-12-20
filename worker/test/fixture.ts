// A small snapshot in the exact shapes ingest/artifacts.py writes.
import { shardPath } from "../src/data";

export const SNAPSHOT = "2027-01-02T12:00:00Z";
const FIELDS = ["id", "c", "t", "cat", "wm", "sen", "visa", "min_usd", "max_usd", "d", "r", "tier", "tags", "ai",
  "loc", "fs", "h", "url"];

type Row = [string, number, string, string, string | null, string | null, number | null, number | null,
  number | null, number, number, number, string[], string[], string, string, number, string];

export const ROWS: Row[] = [
  ["ashby:linear:9f82", 0, "Senior Backend Engineer, Sync Engine", "backend", "remote", "senior", null, 210000, 255000,
    0, 0, 0, ["typescript", "postgresql", "rust"], ["claude-code"], "Remote (US)", "2027-01-02", 3,
    "https://jobs.ashbyhq.com/linear/9f82"],
  ["greenhouse:stripe:5001", 1, "Machine Learning Engineer", "ai-ml", "hybrid", "mid", 1, 180000, 240000, 2, 0, 0,
    ["python", "pytorch"], [], "San Francisco, CA", "2026-12-31", 50, "https://stripe.com/jobs/listing/ml/5001"],
  ["greenhouse:stripe:5002", 1, "Frontend Engineer", "frontend", "onsite", "junior", 0, null, null, 40, 0, 2,
    ["react", "typescript"], [], "New York, NY", "2026-11-23", 960, "https://stripe.com/jobs/listing/fe/5002"],
  ["lever:acme:aa-1", 2, "Staff Site Reliability Engineer", "infra-devops", "remote", "staff", null, 200000, 230000,
    90, 3, 3, ["kubernetes", "golang"], [], "Remote", "2026-10-04", 2160, "https://jobs.lever.co/acme/aa-1"],
  ["ashby:linear:9f90", 0, "Backend Engineer, Integrations", "backend", "remote", "mid", null, 160000, 190000, 1, 1, 1,
    ["typescript", "graphql"], [], "Remote (US)", "2027-01-01", 30, "https://jobs.ashbyhq.com/linear/9f90"],
];

export const COMPACT = {
  v: 1, generated_at: SNAPSHOT, fields: FIELDS, tiers: ["fresh", "active", "extended", "evergreen_or_stalled"],
  companies: [["linear", "Linear"], ["stripe", "Stripe"], ["acme", "Acme"]], jobs: ROWS,
  meta: { total_active: ROWS.length, included: ROWS.length, trimmed: 0 },
};

export const COMPANIES = {
  meta: { snapshot_ts: SNAPSHOT },
  companies: [
    { company_slug: "stripe", company: "Stripe", sector: "fintech", ats_provider: "greenhouse", open_count: 2,
      velocity_7d: 1, velocity_30d: 1, median_days_open: 21, median_time_to_close_hours: 400.5, closed_sample_n: 12,
      share_open_60d_plus: 0, repost_count_90d: 0, direct_ats_ratio: 1 },
    { company_slug: "linear", company: "Linear", sector: "devtools", ats_provider: "ashby", open_count: 2,
      velocity_7d: 2, velocity_30d: 2, median_days_open: 0.5, median_time_to_close_hours: null, closed_sample_n: 0,
      share_open_60d_plus: 0, repost_count_90d: 1, direct_ats_ratio: 1 },
    { company_slug: "acme", company: "Acme", sector: "other", ats_provider: "lever", open_count: 1, velocity_7d: 0,
      velocity_30d: -1, median_days_open: 90, median_time_to_close_hours: 2000, closed_sample_n: 3,
      share_open_60d_plus: 1, repost_count_90d: 1, direct_ats_ratio: 1 },
  ],
};

export const CARD = { name: "dev.jobsboard/jobs" };

export async function files(): Promise<Record<string, unknown>> {
  const out: Record<string, unknown> = {
    "/v1/index-compact.json": COMPACT, "/v1/companies.json": COMPANIES, "/.well-known/mcp/server-card.json": CARD,
  };
  const row = ROWS[0];
  out[await shardPath(row[0])] = {
    canonical_id: row[0], company: "Linear", company_slug: "linear", title: row[2], apply_url: row[17],
    location: row[14], work_model: "remote", seniority: "senior", category: "backend",
    compensation: { min: 210000, max: 255000, currency: "USD", period: "year", min_usd: 210000, max_usd: 255000,
      source: "ats" },
    visa_sponsorship: null, stack_tags: row[12], ai_coding_tools: row[13],
    liveness: { status: "open", first_seen_at: "2027-01-02T09:00:00Z", last_verified_at: SNAPSHOT, days_open: 0,
      repost_count_90d: 0, staleness_tier: "fresh" },
    description_markdown: "Build the sync engine.\n\n- CRDTs\n- Postgres",
    lineage_history: [{ canonical_id: row[0], first_seen_at: "2027-01-02T09:00:00Z", status: "open", closed_at: null }],
  };
  return out;
}
