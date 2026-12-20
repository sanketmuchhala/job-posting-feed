import { beforeEach, describe, expect, it } from "vitest";
import { clearL1 } from "../src/cache";
import worker from "../src/index";
import { ctx, installGlobals, origin } from "./helpers";
import { files, ROWS, SNAPSHOT } from "./fixture";

const URL_ = "https://jobsboard.dev/mcp";
let id = 0;

async function rpc(method: string, params?: unknown, headers: Record<string, string> = {}) {
  const res = await worker.fetch(new Request(URL_, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...headers },
    body: JSON.stringify({ jsonrpc: "2.0", id: ++id, method, ...(params ? { params } : {}) }),
  }), {}, ctx());
  return { res, body: (await res.json()) as any };
}

async function call(name: string, args: Record<string, unknown> = {}) {
  const { body } = await rpc("tools/call", { name, arguments: args });
  return body.result;
}

beforeEach(async () => {
  clearL1();
  installGlobals(origin(await files()));
});

describe("initialize", () => {
  for (const v of ["2026-07-28", "2025-11-25"]) {
    it(`negotiates ${v}`, async () => {
      const { res, body } = await rpc("initialize", { protocolVersion: v, capabilities: {},
        clientInfo: { name: "test", version: "0" } });
      expect(body.result.protocolVersion).toBe(v);
      expect(res.headers.get("mcp-protocol-version")).toBe(v);
      expect(body.result.serverInfo.name).toBe("dev.jobsboard/jobs");
      expect(body.result.capabilities.tools).toBeDefined();
      expect(res.headers.get("mcp-session-id")).toBeNull(); // stateless
    });
  }

  it("offers the latest version to an unknown one", async () => {
    const { body } = await rpc("initialize", { protocolVersion: "2024-01-01", capabilities: {} });
    expect(body.result.protocolVersion).toBe("2026-07-28");
  });

  it("rejects an unsupported MCP-Protocol-Version header", async () => {
    const { res } = await rpc("tools/list", undefined, { "mcp-protocol-version": "1999-01-01" });
    expect(res.status).toBe(400);
  });
});

describe("transport", () => {
  it("answers notifications with 202 and GET with 405", async () => {
    const n = await worker.fetch(new Request(URL_, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) }), {}, ctx());
    expect(n.status).toBe(202);
    const g = await worker.fetch(new Request(URL_), {}, ctx());
    expect(g.status).toBe(405);
  });

  it("rejects malformed JSON, batches and unknown methods", async () => {
    const bad = await worker.fetch(new Request(URL_, { method: "POST", headers: { "content-type": "application/json" },
      body: "{nope" }), {}, ctx());
    expect(((await bad.json()) as any).error.code).toBe(-32700);
    const batch = await worker.fetch(new Request(URL_, { method: "POST", headers: { "content-type": "application/json" },
      body: "[]" }), {}, ctx());
    expect(((await batch.json()) as any).error.code).toBe(-32600);
    expect((await rpc("nope/nope")).body.error.code).toBe(-32601);
  });

  it("checks Mcp-Method and Mcp-Name headers against the body", async () => {
    expect((await rpc("tools/list", undefined, { "mcp-method": "tools/list" })).res.status).toBe(200);
    expect((await rpc("tools/list", undefined, { "mcp-method": "tools/call" })).res.status).toBe(400);
    const r = await rpc("tools/call", { name: "search_jobs", arguments: {} }, { "mcp-name": "get_job" });
    expect(r.res.status).toBe(400);
  });

  it("sends CORS headers", async () => {
    const { res } = await rpc("ping");
    expect(res.headers.get("access-control-allow-origin")).toBe("*");
  });
});

describe("tools/list", () => {
  it("lists 6 read-only tools meeting the quality rubric", async () => {
    const { body } = await rpc("tools/list");
    const tools = body.result.tools;
    expect(tools.map((t: any) => t.name)).toEqual(["search_jobs", "get_job", "list_fresh_jobs",
      "get_company_ghost_stats", "search", "fetch"]);
    expect(body.result.ttlMs).toBe(3_600_000);
    for (const t of tools) {
      expect(t.title).toBeTruthy();
      expect(t.description.length).toBeGreaterThan(80);
      expect(t.annotations).toMatchObject({ readOnlyHint: true, destructiveHint: false, idempotentHint: true,
        openWorldHint: false });
      expect(t.inputSchema.type).toBe("object");
      expect(t.outputSchema.type).toBe("object");
      for (const [name, prop] of Object.entries<any>(t.inputSchema.properties ?? {})) {
        expect(prop.description, `${t.name}.${name}`).toBeTruthy();
      }
    }
    const search = tools[0].inputSchema.properties;
    expect(search.limit).toMatchObject({ minimum: 1, maximum: 25, default: 10 });
    expect(search.exclude_stalled.default).toBe(true);
  });

  it("never uses accusatory wording", async () => {
    const text = JSON.stringify((await rpc("tools/list")).body.result).toLowerCase();
    for (const w of ["fake", "scam", "fraud", "ghost job"]) expect(text).not.toContain(w);
  });
});

describe("search_jobs", () => {
  it("filters, excludes stalled by default, sorts freshest first, and returns text + structuredContent", async () => {
    const r = await call("search_jobs", {});
    expect(r.isError).toBeUndefined();
    const ids = r.structuredContent.jobs.map((j: any) => j.canonical_id);
    expect(ids).toEqual(["ashby:linear:9f82", "ashby:linear:9f90", "greenhouse:stripe:5001", "greenhouse:stripe:5002"]);
    expect(r.structuredContent.observational_note).toContain("not employer hiring intent");
    expect(r.content[0].text).toContain("https://jobs.ashbyhq.com/linear/9f82");
    const all = await call("search_jobs", { exclude_stalled: false });
    expect(all.structuredContent.total_matching).toBe(ROWS.length);
  });

  it("supports q, category, work model, seniority, visa, salary and stack tag", async () => {
    const ids = async (a: Record<string, unknown>) =>
      (await call("search_jobs", a)).structuredContent.jobs.map((j: any) => j.canonical_id);
    expect(await ids({ q: "backend sync" })).toEqual(["ashby:linear:9f82"]);
    expect(await ids({ category: "ai-ml" })).toEqual(["greenhouse:stripe:5001"]);
    expect(await ids({ work_model: "onsite" })).toEqual(["greenhouse:stripe:5002"]);
    expect(await ids({ seniority: "senior" })).toEqual(["ashby:linear:9f82"]);
    expect(await ids({ visa_sponsorship: true })).toEqual(["greenhouse:stripe:5001"]);
    expect(await ids({ visa_sponsorship: false })).toEqual(["greenhouse:stripe:5002"]);
    expect(await ids({ min_salary_usd: 200000 })).toEqual(["ashby:linear:9f82", "greenhouse:stripe:5001"]);
    expect(await ids({ stack_tag: "rust" })).toEqual(["ashby:linear:9f82"]);
  });

  it("delta-syncs with updated_since", async () => {
    const r = await call("search_jobs", { updated_since: "2027-01-01T00:00:00Z" });
    expect(r.structuredContent.jobs.map((j: any) => j.canonical_id)).toEqual(["ashby:linear:9f82", "ashby:linear:9f90"]);
    const bad = await call("search_jobs", { updated_since: "yesterday-ish" });
    expect(bad.isError).toBe(true);
  });

  it("paginates with an opaque cursor bound to the filters and snapshot", async () => {
    const p1 = await call("search_jobs", { limit: 2 });
    expect(p1.structuredContent.returned).toBe(2);
    const cursor = p1.structuredContent.next_cursor;
    expect(cursor).toBeTruthy();
    const p2 = await call("search_jobs", { limit: 2, cursor });
    expect(p2.structuredContent.jobs.map((j: any) => j.canonical_id)).toEqual(["greenhouse:stripe:5001",
      "greenhouse:stripe:5002"]);
    expect(p2.structuredContent.next_cursor).toBeNull();
    const wrong = await call("search_jobs", { limit: 2, cursor, category: "backend" });
    expect(wrong.isError).toBe(true);
  });

  it("validates bounds", async () => {
    expect((await call("search_jobs", { limit: 26 })).isError).toBe(true);
    expect((await call("search_jobs", { category: "sales" })).isError).toBe(true);
  });
});

describe("other tools", () => {
  it("get_job returns Markdown, apply URL, compensation and history", async () => {
    const r = await call("get_job", { canonical_id: "ashby:linear:9f82" });
    expect(r.structuredContent.apply_url).toBe("https://jobs.ashbyhq.com/linear/9f82");
    expect(r.structuredContent.description_markdown).toContain("CRDTs");
    expect(r.structuredContent.compensation.source).toBe("ats");
    expect(r.structuredContent.lineage_history).toHaveLength(1);
    const missing = await call("get_job", { canonical_id: "ashby:linear:nope" });
    expect(missing.isError).toBe(true);
  });

  it("list_fresh_jobs honours hours and excludes reposts by default", async () => {
    const r = await call("list_fresh_jobs", { hours: 24 });
    expect(r.structuredContent.jobs.map((j: any) => j.canonical_id)).toEqual(["ashby:linear:9f82"]);
    const wide = await call("list_fresh_jobs", { hours: 72, include_reposts: true });
    expect(wide.structuredContent.jobs.map((j: any) => j.canonical_id)).toEqual(["ashby:linear:9f82",
      "ashby:linear:9f90", "greenhouse:stripe:5001"]);
    expect((await call("list_fresh_jobs", { hours: 73 })).isError).toBe(true);
  });

  it("get_company_ghost_stats: one company or a ranked list, with sample sizes", async () => {
    const one = await call("get_company_ghost_stats", { company_slug: "Stripe" });
    expect(one.structuredContent.companies[0]).toMatchObject({ company_slug: "stripe", closed_sample_n: 12 });
    expect(one.content[0].text).toContain("n=12");
    const ranked = await call("get_company_ghost_stats", { sort_by: "median_days_open", limit: 2 });
    expect(ranked.structuredContent.companies.map((c: any) => c.company_slug)).toEqual(["acme", "stripe"]);
    expect(ranked.structuredContent.snapshot_ts).toBe(SNAPSHOT);
    expect((await call("get_company_ghost_stats", { company_slug: "nobody" })).isError).toBe(true);
  });

  it("search and fetch follow the deep-research shapes with non-empty URLs", async () => {
    const s = await call("search", { query: "machine learning" });
    expect(s.structuredContent.results[0]).toMatchObject({ id: "greenhouse:stripe:5001",
      url: "https://stripe.com/jobs/listing/ml/5001" });
    for (const r of s.structuredContent.results) expect(r.url).toMatch(/^https:\/\//);
    expect(JSON.parse(s.content[0].text).results).toHaveLength(s.structuredContent.results.length);
    const loose = await call("search", { query: "kubernetes wizard ninja" });
    expect(loose.structuredContent.results.length).toBe(0); // the only kubernetes role is stalled
    const f = await call("fetch", { id: "ashby:linear:9f82" });
    expect(f.structuredContent).toMatchObject({ id: "ashby:linear:9f82", url: "https://jobs.ashbyhq.com/linear/9f82" });
    expect(f.structuredContent.text).toContain("sync engine");
  });

  it("unknown tool is a JSON-RPC error", async () => {
    const { body } = await rpc("tools/call", { name: "apply_to_job", arguments: {} });
    expect(body.error.code).toBe(-32602);
  });
});

describe("outputSchema conformance", () => {
  it("every tool's structuredContent parses with its declared output schema", async () => {
    const { OUTPUTS } = await import("../src/tools");
    const cases: [keyof typeof OUTPUTS, Record<string, unknown>][] = [
      ["search_jobs", {}], ["list_fresh_jobs", { hours: 72 }], ["get_job", { canonical_id: "ashby:linear:9f82" }],
      ["get_company_ghost_stats", {}], ["search", { query: "engineer" }], ["fetch", { id: "ashby:linear:9f82" }],
    ];
    for (const [name, args] of cases) {
      const r = await call(name, args);
      const parsed = OUTPUTS[name].safeParse(r.structuredContent);
      expect(parsed.success, `${name}: ${parsed.success ? "" : JSON.stringify(parsed.error.issues)}`).toBe(true);
    }
  });
});
