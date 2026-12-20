import { beforeEach, describe, expect, it } from "vitest";
import { clearL1, L1_TTL_MS, L2_TTL_S, loadStaticJson, normalizeUrl, notModified, SWR_S, UpstreamError } from "../src/cache";
import { ctx, fetcherFor, MemoryCache, origin } from "./helpers";

const O = "https://jobsboard.dev";

describe("normalizeUrl", () => {
  it("strips tracking params, sorts the rest, forces the canonical host", () => {
    expect(normalizeUrl("http://www.example.com/v1/x.json?utm_source=a&b=2&a=1&fbclid=z#top", O))
      .toBe("https://jobsboard.dev/v1/x.json?a=1&b=2");
    expect(normalizeUrl("/v1/jobs.json?gclid=1", O)).toBe("https://jobsboard.dev/v1/jobs.json");
  });
});

describe("loadStaticJson", () => {
  beforeEach(() => clearL1());

  it("serves from L1 within 10 minutes without touching L2 or origin", async () => {
    const o = origin({ "/a.json": { n: 1 } });
    let t = 1_000_000;
    const opts = { origin: O, fetcher: fetcherFor(o), cache: new MemoryCache() as unknown as Cache, now: () => t };
    expect(await loadStaticJson("/a.json", opts)).toEqual({ n: 1 });
    t += L1_TTL_MS - 1;
    expect(await loadStaticJson("/a.json?utm_campaign=x", opts)).toEqual({ n: 1 });
    expect(o.calls.length).toBe(1);
  });

  it("falls back to the PoP cache (L2) after L1 expires", async () => {
    const o = origin({ "/a.json": { n: 1 } });
    const cache = new MemoryCache();
    let t = 1_000_000;
    const c = ctx();
    const opts = { origin: O, fetcher: fetcherFor(o), cache: cache as unknown as Cache, now: () => t, ctx: c };
    await loadStaticJson("/a.json", opts);
    await Promise.all(c.waits);
    expect(cache.store.has("https://jobsboard.dev/a.json")).toBe(true);
    clearL1();
    t += 60_000;
    expect(await loadStaticJson("/a.json", opts)).toEqual({ n: 1 });
    expect(o.calls.length).toBe(1);
  });

  it("serves stale from L2 inside the SWR window and revalidates in the background with If-None-Match", async () => {
    const o = origin({ "/a.json": { n: 1 } }, { "/a.json": '"v1"' });
    const cache = new MemoryCache();
    let t = 1_000_000;
    const c = ctx();
    const opts = { origin: O, fetcher: fetcherFor(o), cache: cache as unknown as Cache, now: () => t, ctx: c };
    await loadStaticJson("/a.json", opts);
    await Promise.all(c.waits);
    clearL1();
    t += (L2_TTL_S + SWR_S / 2) * 1000;
    expect(await loadStaticJson("/a.json", opts)).toEqual({ n: 1 });
    await Promise.all(c.waits);
    expect(o.calls.length).toBe(2);
    expect(o.calls[1].headers["if-none-match"]).toBe('"v1"');
  });

  it("returns stale data when the origin fails, and throws only with nothing cached", async () => {
    const o = origin({ "/a.json": { n: 1 } });
    let t = 1_000_000;
    const opts = { origin: O, fetcher: fetcherFor(o), cache: null, now: () => t };
    await loadStaticJson("/a.json", opts);
    o.status = 502;
    t += L1_TTL_MS + 1;
    expect(await loadStaticJson("/a.json", opts)).toEqual({ n: 1 });
    await expect(loadStaticJson("/missing.json", opts)).rejects.toBeInstanceOf(UpstreamError);
  });

  it("coalesces concurrent loads into one origin request", async () => {
    const o = origin({ "/a.json": { n: 1 } });
    const opts = { origin: O, fetcher: fetcherFor(o), cache: null };
    await Promise.all([1, 2, 3, 4].map(() => loadStaticJson("/a.json", opts)));
    expect(o.calls.length).toBe(1);
  });
});

describe("notModified", () => {
  it("answers 304 when If-None-Match matches", () => {
    const req = new Request("https://jobsboard.dev/ai", { headers: { "if-none-match": 'W/"x", W/"abc"' } });
    expect(notModified(req, 'W/"abc"')?.status).toBe(304);
    expect(notModified(req, 'W/"zzz"')).toBeNull();
  });
});
