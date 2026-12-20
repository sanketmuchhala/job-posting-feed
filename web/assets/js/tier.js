// Observational longevity (same thresholds as ingest/lineage.py staleness). Neutral wording on purpose:
// a long-open role is often evergreen or multi-headcount hiring.
export const STALE_TIP = "Observed from public ATS snapshots; does not assert hiring intent";
export const TIER_LABELS = { fresh: "Fresh <7d", active: "Active", extended: "Extended",
  evergreen_or_stalled: "Evergreen / Recycled" };
export function tierFor(job, now = new Date()) {
  const stamps = [job.posted_at, job.first_seen_at].filter(Boolean).map((d) => Date.parse(d)).filter((t) => !Number.isNaN(t));
  if (!stamps.length) return null;
  const days = Math.max(0, Math.floor((now.getTime() - Math.min(...stamps)) / 86400000));
  const reposts = Number(job.repost_count_90d) || 0;
  if (days <= 7 && reposts === 0) return "fresh";
  if (days <= 30 && reposts <= 1) return "active";
  if (days <= 60 && reposts <= 2) return "extended";
  return "evergreen_or_stalled";
}
