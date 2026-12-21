// WebMCP registration and tool behaviour against a fake document.modelContext.
import { test } from "node:test";
import assert from "node:assert/strict";
import { capped, register, TOOLS } from "../assets/webmcp.js";

const COMPACT = {
  v: 1, generated_at: "2027-01-02T12:00:00Z", tiers: ["fresh", "active", "extended", "evergreen_or_stalled"],
  fields: ["id", "c", "t", "cat", "wm", "sen", "visa", "min_usd", "max_usd", "d", "r", "tier", "tags", "ai", "loc",
    "fs", "h", "url"],
  companies: [["linear", "Linear"], ["acme", "Acme"]],
  jobs: Array.from({ length: 40 }, (_, i) => [`ashby:linear:${i}`, i % 2, `Backend Engineer ${i} ${"x".repeat(40)}`,
    "backend", "remote", "mid", i === 3 ? 1 : null, 150000, 190000, i, 0, i > 30 ? 3 : 0, ["rust"], [], "Remote (US)",
    "2027-01-01", 24, `https://jobs.ashbyhq.com/linear/${i}`]),
  meta: { total_active: 40, included: 40, trimmed: 0 },
};
const COMPANIES = { companies: [{ company_slug: "linear", company: "Linear", open_count: 20, velocity_30d: 4,
  median_days_open: 9, median_time_to_close_hours: 300, closed_sample_n: 7, share_open_60d_plus: 0.1 }] };

globalThis.fetch = async (path) => new Response(JSON.stringify(String(path).includes("companies") ? COMPANIES : COMPACT));

function fakePage() {
  const registered = [];
  const listeners = {};
  // As the spec does: a tool is removed when the signal it was registered with aborts. No unregisterTool, and a
  // call to one would throw, so the test fails if the page ever relies on it again.
  const registerTool = (tool, opts) => {
    const entry = { tool, opts };
    registered.push(entry);
    opts.signal.addEventListener("abort", () => registered.splice(registered.indexOf(entry), 1), { once: true });
  };
  const doc = { modelContext: new Proxy({ registerTool }, { get(target, key) {
    if (key === "unregisterTool") throw new Error("unregisterTool is not part of WebMCP");
    return target[key];
  } }) };
  const win = { addEventListener: (type, fn) => { listeners[type] = fn; } };
  return { doc, win, registered, listeners };
}

test("registers both tools with schemas and read-only annotations, and removes them on pagehide by aborting", () => {
  const { doc, win, registered, listeners } = fakePage();
  const controller = register(doc, win);
  assert.deepEqual(registered.map((r) => r.tool.name), ["jobsboard_search_live", "jobsboard_get_company_pulse"]);
  for (const { tool, opts } of registered) {
    assert.deepEqual(tool.annotations, { readOnlyHint: true, untrustedContentHint: true });
    assert.ok(tool.inputSchema && tool.outputSchema && tool.description.length <= 500);
    assert.ok(opts.signal instanceof AbortSignal);
  }
  listeners.pagehide();
  assert.equal(controller.signal.aborted, true);
  assert.equal(registered.length, 0);
});

test("does nothing without WebMCP", () => {
  assert.equal(register({}, { addEventListener() {} }), null);
});

test("search results stay under 1,500 characters and skip stalled roles", async () => {
  const out = await TOOLS[0].execute({ q: "backend rust", limit: 10 });
  assert.ok(JSON.stringify(out).length <= 1500);
  assert.ok(out.jobs.length > 0 && out.jobs.every((j) => j.url.startsWith("https://")));
  assert.equal(out.total, 31); // 40 minus the 9 with tier 3
  const visa = await TOOLS[0].execute({ visa_sponsorship: true });
  assert.equal(visa.total, 1);
});

test("company pulse and abort handling", async () => {
  const hit = await TOOLS[1].execute({ company_slug: "Linear" });
  assert.equal(hit.found, true);
  assert.equal(hit.closed_sample_n, 7);
  assert.equal((await TOOLS[1].execute({ company_slug: "nobody" })).found, false);
  const c = new AbortController();
  c.abort();
  await assert.rejects(TOOLS[0].execute({}, { signal: c.signal }), { name: "AbortError" });
});

test("capped keeps the largest prefix that fits", () => {
  const out = capped({ note: "n" }, "items", Array.from({ length: 100 }, (_, i) => ({ i, pad: "y".repeat(50) })));
  assert.ok(JSON.stringify(out).length <= 1500 && out.truncated === true && out.items.length > 0);
});
