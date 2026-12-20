import { beforeEach, describe, expect, it } from "vitest";
import { clearL1 } from "../src/cache";
import worker from "../src/index";
import { ctx, installGlobals, origin } from "./helpers";
import { files } from "./fixture";

const ESC = "\x1b";
const strip = (s: string) => s.replace(/\x1b\]8;;[^\x1b]*\x1b\\/g, "").replace(/\x1b\[[0-9;]*m/g, "");

async function get(path: string, headers: Record<string, string> = {}) {
  return worker.fetch(new Request(`https://jobsboard.dev${path}`, { headers }), {}, ctx());
}

beforeEach(async () => {
  clearL1();
  installGlobals(origin(await files()));
});

describe("terminal mode", () => {
  it("curl gets a coloured 92-column table with OSC-8 links and a footer", async () => {
    const res = await get("/backend", { "user-agent": "curl/8.7.1" });
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("text/plain");
    expect(res.headers.get("vary")).toBe("Accept, User-Agent");
    const body = await res.text();
    expect(body).toContain(`${ESC}[1;36m`);
    expect(body).toContain(`${ESC}]8;;https://jobs.ashbyhq.com/linear/9f82${ESC}\\`);
    expect(body).toContain("claude mcp add --transport http jobsboard https://jobsboard.dev/mcp");
    expect(body).toContain("https://jobsboard.dev/v1/jobs.json");
    for (const line of strip(body).split("\n")) expect([...line].length).toBeLessThanOrEqual(92);
  });

  for (const ua of ["Wget/1.21.4", "HTTPie/3.2.2", "xh/0.22.0", "curlie/1.7",
    "Mozilla/5.0 (Windows NT; Windows NT 10.0; en-US) WindowsPowerShell/5.1.22621"]) {
    it(`detects ${ua.split("/")[0]}`, async () => {
      const res = await get("/ai", { "user-agent": ua });
      expect(res.status).toBe(200);
    });
  }

  it("?no-color=1 drops ANSI and OSC-8 and prints URLs", async () => {
    const body = await (await get("/backend?no-color=1", { "user-agent": "curl/8" })).text();
    expect(body).not.toContain(ESC);
    expect(body).toContain("https://jobs.ashbyhq.com/linear/9f82");
    const txt = await (await get("/backend?format=txt", { "user-agent": "Mozilla/5.0" })).text();
    expect(txt).not.toContain(ESC);
  });

  it("?fresh=24h keeps only roles first seen within 24 hours without reposts", async () => {
    const body = strip(await (await get("/backend?fresh=24h", { "user-agent": "curl/8" })).text());
    expect(body).toContain("Linear");
    expect(body).toContain("Senior Backend Engineer");
    expect(body).not.toContain("Integrations"); // 30 h old and a repost
    const fresh = strip(await (await get("/fresh", { "user-agent": "curl/8" })).text());
    expect(fresh).toContain("1 direct-ATS roles");
  });

  it("route filters, ?remote=1, ?h1b=1, ?q and ?limit", async () => {
    const t = async (p: string) => strip(await (await get(p, { "user-agent": "curl/8" })).text());
    expect(await t("/ai")).toContain("Machine Learning Engineer");
    expect(await t("/h1b")).toContain("Stripe");
    expect(await t("/remote")).not.toContain("Stripe");
    expect(await t("/backend?q=integrations")).toContain("Integrations");
    expect(await t("/backend?q=integrations")).not.toContain("Sync Engine");
    expect(await t("/backend?limit=1")).toContain("2 direct-ATS roles");
    expect(await t("/ai?h1b=1")).toContain("visa sponsorship");
  });

  it("answers 304 to a matching If-None-Match", async () => {
    const first = await get("/ai", { "user-agent": "curl/8" });
    const etag = first.headers.get("etag") as string;
    const again = await get("/ai", { "user-agent": "curl/8", "if-none-match": etag });
    expect(again.status).toBe(304);
  });
});

describe("content negotiation", () => {
  it("Accept: text/markdown returns a Markdown table with front matter and Vary", async () => {
    const res = await get("/ai", { accept: "text/markdown", "user-agent": "Mozilla/5.0" });
    expect(res.headers.get("content-type")).toContain("text/markdown");
    expect(res.headers.get("vary")).toBe("Accept, User-Agent");
    const md = await res.text();
    expect(md.startsWith("---\nsource: https://jobsboard.dev/ai\n")).toBe(true);
    expect(md).toContain("| Company | Role | Location / Mode | Comp (USD) | Open | Reposts (90d) | Direct ATS Apply |");
    expect(md).toContain("https://stripe.com/jobs/listing/ml/5001");
    expect((await (await get("/ai?format=md")).text()).startsWith("---")).toBe(true);
  });

  it("?format=json returns JSON", async () => {
    const res = await get("/remote?format=json");
    const body = (await res.json()) as any;
    expect(body.jobs.every((j: any) => j.work_model === "remote")).toBe(true);
    expect(body.observational_note).toContain("not employer hiring intent");
  });

  it("browsers are redirected to the board with the route as a tag", async () => {
    const res = await get("/h1b", { "user-agent": "Mozilla/5.0 (Macintosh) AppleWebKit/605 Safari/605",
      accept: "text/html" });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("https://jobsboard.dev/?tag=h1b");
    expect(res.headers.get("vary")).toBe("Accept, User-Agent");
  });

  it("returns 503 with Retry-After when there is no data at all", async () => {
    clearL1();
    installGlobals(origin({}));
    const res = await get("/ai", { "user-agent": "curl/8" });
    expect(res.status).toBe(503);
    expect(res.headers.get("retry-after")).toBe("60");
  });
});
