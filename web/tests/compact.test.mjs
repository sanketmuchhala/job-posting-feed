// The browser decoder returns exactly what ingest/compact.py decodes (shared fixture in worker/test/).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { b64uuid, decodeCompact, staleness } from "../assets/js/compact.js";

const parity = JSON.parse(readFileSync(new URL("../../worker/test/compact-v2.json", import.meta.url), "utf8"));

test("format 2 decodes field for field like ingest/compact.py", () => {
  assert.deepEqual(decodeCompact(structuredClone(parity.doc)), parity.expected);
});

test("format 1 still decodes", () => {
  const v1 = { v: 1, generated_at: "2027-01-02T12:00:00Z", tiers: ["fresh", "active", "extended", "evergreen_or_stalled"],
    fields: ["id", "c", "t", "cat", "wm", "sen", "visa", "min_usd", "max_usd", "d", "r", "tier", "tags", "ai", "loc", "fs",
      "h", "url"], companies: [["acme", "Acme"]],
    jobs: [["greenhouse:acme:1", 0, "SRE", "infra-devops", "remote", null, 1, null, null, 2, 0, 0, ["go"], [], "Remote",
      "2027-01-01", 30, "https://boards.greenhouse.io/acme/jobs/1"]], meta: { total_active: 1, included: 1, trimmed: 0 } };
  const [j] = decodeCompact(v1);
  assert.equal(j.id, "greenhouse:acme:1");
  assert.equal(j.visa_sponsorship, true);
  assert.equal(j.apply_url, "https://boards.greenhouse.io/acme/jobs/1");
});

test("UUIDs and tiers", () => {
  assert.equal(b64uuid("PxwqnlttTH6PkKGyw9Tl9g"), "3f1c2a9e-5b6d-4c7e-8f90-a1b2c3d4e5f6");
  assert.deepEqual([staleness(3, 0), staleness(20, 1), staleness(50, 2), staleness(61, 0)],
    ["fresh", "active", "extended", "evergreen_or_stalled"]);
  assert.throws(() => decodeCompact({ v: 9 }));
});

test("WebMCP search sees every role: category file, or all category files when the full index was trimmed", async () => {
  const { searchLive } = await import("../assets/webmcp.js");
  const trimmed = { ...structuredClone(parity.doc), n: 0, runs: [], cols: Object.fromEntries(Object.keys(parity.doc.cols)
    .map((k) => [k, []])), meta: { total_active: parity.doc.n, included: 0, trimmed: parity.doc.n } };
  const empty = { ...trimmed, meta: { total_active: 0, included: 0, trimmed: 0 } };
  const asked = [];
  globalThis.fetch = async (path) => {
    asked.push(String(path));
    const p = String(path);
    const body = p.endsWith("index-compact.json") ? trimmed : p.endsWith("/backend.json") ? parity.doc : empty;
    return new Response(JSON.stringify(body));
  };
  const all = await searchLive({ q: "", exclude_stalled: false, limit: 10 });
  assert.equal(all.total, parity.doc.n); // from the category files, not the empty trimmed index
  assert.ok(asked.some((p) => p.endsWith("v1/index/backend.json")));
});
