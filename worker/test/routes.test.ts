import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it } from "vitest";
import { clearL1 } from "../src/cache";
import worker from "../src/index";
import { ctx, installGlobals, origin } from "./helpers";

const card = { name: "dev.jobsboard/jobs", remotes: [{ type: "streamable-http", url: "https://jobsboard.dev/mcp" }] };

describe("routing", () => {
  beforeEach(() => {
    clearL1();
    installGlobals(origin({ "/.well-known/mcp/server-card.json": card }));
  });

  it("serves the server card as application/json with CORS", async () => {
    const res = await worker.fetch(new Request("https://jobsboard.dev/mcp/server-card"), {}, ctx());
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("application/json");
    expect(res.headers.get("access-control-allow-origin")).toBe("*");
    expect(await res.json()).toEqual(card);
  });

  it("answers CORS preflight", async () => {
    const res = await worker.fetch(new Request("https://jobsboard.dev/mcp", { method: "OPTIONS" }), {}, ctx());
    expect(res.status).toBe(204);
    expect(res.headers.get("access-control-allow-headers")).toContain("mcp-protocol-version");
  });

  it("404s anything else", async () => {
    const res = await worker.fetch(new Request("https://jobsboard.dev/v1/jobs.json"), {}, ctx());
    expect(res.status).toBe(404);
  });

  it("binds only exact paths, never a wildcard", () => {
    const cfg = readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8");
    const patterns = [...cfg.matchAll(/"pattern":\s*"([^"]+)"/g)].map((m) => m[1]);
    expect(patterns.sort()).toEqual(["jobsboard.dev/ai", "jobsboard.dev/backend", "jobsboard.dev/fresh",
      "jobsboard.dev/h1b", "jobsboard.dev/mcp", "jobsboard.dev/mcp/server-card", "jobsboard.dev/remote"]);
    expect(patterns.some((p) => p.includes("*"))).toBe(false);
    expect(cfg).not.toMatch(/kv_namespaces|durable_objects|d1_databases|r2_buckets/);
  });
});
