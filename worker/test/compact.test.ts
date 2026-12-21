// Format 2 of v1/index-compact.json: the Worker decodes exactly what Python wrote, routes category searches to
// v1/index/{category}.json, and searches every role even when the single file had to leave some out.
import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it } from "vitest";
import { clearL1 } from "../src/cache";
import { type CompactDocV2, decode, plainJob, staleness } from "../src/data";
import worker from "../src/index";
import { hasWord } from "../src/tools";
import { ctx, installGlobals, origin, type Origin } from "./helpers";

const parity = JSON.parse(readFileSync(new URL("./compact-v2.json", import.meta.url), "utf8")) as {
  doc: CompactDocV2;
  expected: Record<string, unknown>[];
};

function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x)) as T;
}

/** A format-2 document holding `rows` jobs of one category, `trimmed` of them reported as left out. */
function synthetic(category: string, rows: number, offset = 0, trimmed = 0): CompactDocV2 {
  const t: string[] = [];
  const x: number[] = [];
  for (let i = 0; i < rows; i++) {
    t.push(`${category} engineer ${offset + i}`);
    x.push(i === 0 ? 1000 + offset : 1);
  }
  const zeros = Array(rows).fill(0);
  return {
    v: 2, generated_at: "2027-01-10T12:00:00Z", n: rows, tiers: ["fresh", "active", "extended", "evergreen_or_stalled"],
    companies: [[`co-${category}`, `Co ${category}`, `greenhouse:co-${category}:`,
      [`https://boards.greenhouse.io/co-${category}/jobs/{x}`]]],
    runs: [[0, rows]],
    dict: { cat: [category], wm: ["remote"], sen: ["senior"], tags: ["python"], ai: [], loc: ["Remote"] },
    cols: { x, u: zeros, t, cat: zeros, wm: zeros, sen: zeros, visa: Array(rows).fill(-1), lo: Array(rows).fill(null),
      hi: Array(rows).fill(null), d: zeros.map((_, i) => i % 40), r: zeros, fs: zeros, h: Array(rows).fill(null),
      tags: Array.from({ length: rows }, () => [0]), ai: Array.from({ length: rows }, () => []), loc: zeros },
    meta: { total_active: rows + trimmed, included: rows, trimmed },
  };
}

async function search(o: Origin, args: Record<string, unknown>) {
  installGlobals(o);
  const res = await worker.fetch(new Request("https://jobsboard.dev/mcp", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "search_jobs", arguments: args } }),
  }), {}, ctx());
  return ((await res.json()) as any).result.structuredContent;
}

beforeEach(() => clearL1());

describe("format 2 decoder", () => {
  it("returns exactly the rows ingest/compact.py decodes", () => {
    const got = decode(clone(parity.doc)).jobs.map((j) => {
      const { ord: _ord, ...rest } = plainJob(j);
      return { ...rest, category: rest.category || null };
    });
    expect(got).toEqual(parity.expected);
  });

  it("derives the staleness tier like ingest/lineage.py", () => {
    expect([staleness(3, 0), staleness(3, 1), staleness(45, 2), staleness(10, 3)])
      .toEqual(["fresh", "active", "extended", "evergreen_or_stalled"]);
  });

  it("decodes a full-size index quickly", () => {
    const doc = synthetic("backend", 15_000);
    const text = JSON.stringify(doc);
    const t0 = performance.now();
    const jobs = decode(JSON.parse(text)).jobs;
    const ms = performance.now() - t0;
    expect(jobs).toHaveLength(15_000);
    expect(jobs[14_999].id).toBe("greenhouse:co-backend:15999");
    expect(jobs[14_999].apply_url).toBe("https://boards.greenhouse.io/co-backend/jobs/15999");
    console.log(`parse + decode of 15,000 rows: ${ms.toFixed(1)} ms (${(text.length / 1e6).toFixed(2)} MB raw)`);
    expect(ms).toBeLessThan(250); // generous for slow CI machines; the number above is the measurement
  });
});

describe("search coverage", () => {
  it("reads the category file when a category is given", async () => {
    const o = origin({ "/v1/index-compact.json": synthetic("backend", 3), "/v1/index/ai-ml.json": synthetic("ai-ml", 7) });
    const out = await search(o, { category: "ai-ml", limit: 25 });
    expect(out.total_matching).toBe(7);
    expect(o.calls.map((c) => new URL(c.url).pathname)).toEqual(["/v1/index/ai-ml.json"]);
  });

  it("falls back to the full index when the category file is missing", async () => {
    const o = origin({ "/v1/index-compact.json": synthetic("backend", 3) });
    const out = await search(o, { category: "backend", limit: 25 });
    expect(out.total_matching).toBe(3);
  });

  it("merges the category files when the single index left roles out", async () => {
    const files: Record<string, unknown> = { "/v1/index-compact.json": synthetic("backend", 2, 0, 5) };
    const cats = ["ai-ml", "backend", "frontend", "fullstack", "infra-devops", "mobile", "data", "security", "other"];
    cats.forEach((c, i) => { files[`/v1/index/${c}.json`] = synthetic(c, i + 1, 100 * i); });
    const out = await search(origin(files), { limit: 25 });
    expect(out.total_matching).toBe(45); // 1 + 2 + ... + 9: every role, not the 2 in the trimmed file
  });

  it("uses the single index alone when nothing was left out", async () => {
    const o = origin({ "/v1/index-compact.json": synthetic("backend", 4) });
    const out = await search(o, { limit: 25 });
    expect(out.total_matching).toBe(4);
    expect(o.calls).toHaveLength(1);
  });
});

describe("whole-job output", () => {
  it("the CLI JSON format carries every field of a format-2 job", async () => {
    installGlobals(origin({ "/v1/index-compact.json": clone(parity.doc), "/v1/index/backend.json": clone(parity.doc) }));
    const res = await worker.fetch(new Request("https://jobsboard.dev/backend?format=json",
      { headers: { "user-agent": "curl/8.5.0" } }), {}, ctx());
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    expect(body.jobs.length).toBeGreaterThan(0);
    for (const j of body.jobs) {
      expect(typeof j.id).toBe("string");
      expect(String(j.apply_url)).toMatch(/^https:\/\//);
      expect(Array.isArray(j.stack_tags)).toBe(true);
      expect(j).not.toHaveProperty("ord");
      expect(parity.expected.some((e) => e.id === j.id && e.apply_url === j.apply_url)).toBe(true);
    }
  });
});

describe("keyword matching", () => {
  it("matches whole words exactly like splitting into words", () => {
    const words = (s: string) => s.toLowerCase().split(/[^a-z0-9+#.]+/).filter(Boolean);
    const texts = ["senior c++ engineer, node.js", "ml engineer (rust) remote", "engineering manager", "c# / .net dev",
      "go-to-market engineer", "golang", "data engineer ii"];
    const terms = ["engineer", "c++", "c#", "node.js", "rust", "go", "golang", "net", ".net", "ii", "engineering", "ml"];
    for (const t of texts) for (const term of terms) expect(hasWord(t.toLowerCase(), term)).toBe(words(t).includes(term));
  });
});
