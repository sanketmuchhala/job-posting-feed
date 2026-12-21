// Decoder for v1/index-compact.json and v1/index/{category}.json (ingest/compact.py documents the format).
// Format 2 is columnar and dictionary-encoded and holds every open role; format 1 (older exports) is one array per
// job. Both decode to the same plain objects, field for field what ingest/compact.py's decode() returns.

const TIERS = ["fresh", "active", "extended", "evergreen_or_stalled"];
const DAY_MS = 86_400_000;

/** ingest/lineage.py staleness(): the tier follows from days open and reposts. */
export function staleness(days, reposts) {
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

/** 22 base64url characters (16 bytes) back to a lowercase, hyphenated UUID. */
export function b64uuid(s) {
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

function decodeV2(doc) {
  const c = doc.cols;
  const d = doc.dict;
  const today = Date.parse(`${doc.generated_at.slice(0, 10)}T00:00:00Z`);
  const dates = new Map();
  const dateAt = (off) => {
    if (!dates.has(off)) dates.set(off, new Date(today - off * DAY_MS).toISOString().slice(0, 10));
    return dates.get(off);
  };
  const out = new Array(doc.n);
  let i = 0;
  for (const [ci, count] of doc.runs) {
    const [slug, name, prefix, raw] = doc.companies[ci];
    const templates = raw.map((t) => t.split("{x}"));
    let last = 0;
    for (let k = 0; k < count; k++, i++) {
      const x = c.x[i];
      let ext;
      let id;
      if (typeof x === "number") {
        last += x;
        ext = String(last);
        id = prefix + ext;
      } else if (x.startsWith("=")) {
        id = x.slice(1);
        ext = id.split(":").slice(2).join(":");
      } else if (x.startsWith("~")) {
        ext = b64uuid(x.slice(1));
        id = prefix + ext;
      } else {
        ext = x;
        id = prefix + x;
      }
      const u = c.u[i];
      const days = c.d[i];
      const off = c.fs[i] === null ? null : c.fs[i] + days;
      const visa = c.visa[i];
      out[i] = {
        id,
        company_slug: slug,
        company: name,
        title: c.t[i],
        category: c.cat[i] >= 0 ? d.cat[c.cat[i]] : null,
        work_model: c.wm[i] >= 0 ? d.wm[c.wm[i]] : null,
        seniority: c.sen[i] >= 0 ? d.sen[c.sen[i]] : null,
        visa_sponsorship: visa === 1 ? true : visa === 0 ? false : null,
        min_usd: c.lo[i],
        max_usd: c.hi[i],
        days_open: days,
        repost_count_90d: c.r[i],
        staleness_tier: staleness(days, c.r[i]),
        stack_tags: c.tags[i].map((t) => d.tags[t]),
        ai_coding_tools: c.ai[i].map((t) => d.ai[t]),
        location: d.loc[c.loc[i]],
        first_seen: off === null ? "" : dateAt(off),
        hours_since_first_seen: off === null || c.h[i] === null ? null : c.h[i] + 24 * off,
        apply_url: typeof u === "number" ? templates[u].join(ext) : u,
      };
    }
  }
  return out;
}

function decodeV1(doc) {
  const at = Object.fromEntries(doc.fields.map((f, i) => [f, i]));
  const tiers = doc.tiers && doc.tiers.length ? doc.tiers : TIERS;
  return doc.jobs.map((r) => {
    const co = doc.companies[r[at.c]] || ["", ""];
    const visa = r[at.visa];
    return {
      id: r[at.id], company_slug: co[0], company: co[1], title: r[at.t], category: r[at.cat] ?? null,
      work_model: r[at.wm] ?? null, seniority: r[at.sen] ?? null,
      visa_sponsorship: visa === 1 ? true : visa === 0 ? false : null,
      min_usd: r[at.min_usd] ?? null, max_usd: r[at.max_usd] ?? null, days_open: r[at.d] ?? 0,
      repost_count_90d: r[at.r] ?? 0, staleness_tier: tiers[r[at.tier]] || "active", stack_tags: r[at.tags] || [],
      ai_coding_tools: r[at.ai] || [], location: r[at.loc] || "", first_seen: r[at.fs] || "",
      hours_since_first_seen: at.h === undefined ? null : r[at.h] ?? null, apply_url: r[at.url],
    };
  });
}

/** Every job in a compact index document, as plain objects. */
export function decodeCompact(doc) {
  if (doc && doc.v === 2) return decodeV2(doc);
  if (doc && Array.isArray(doc.jobs) && Array.isArray(doc.fields)) return decodeV1(doc);
  throw new Error("unsupported compact index format");
}
