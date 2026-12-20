// Three-tier read path for the static JSON the Worker serves from:
//   L1  in-isolate Map, 10 minutes (an isolate serves many requests; zero cost)
//   L2  this PoP's Cache API (caches.default), 15 minutes + stale-while-revalidate 300 s
//   L3  the origin: GitHub Pages behind Cloudflare (itself edge-cached by the Cache Rule)
// Keys are normalized https://jobsboard.dev/... URLs with tracking parameters removed, so
// ?utm_source=x and friends never fragment the cache.

export const L1_TTL_MS = 10 * 60 * 1000;
export const L2_TTL_S = 15 * 60;
export const SWR_S = 300;
const TRACKING = /^(utm_[a-z]+|fbclid|gclid|dclid|msclkid|mc_[a-z]+|ref|ref_src|igshid|_ga|_gl)$/i;

interface Entry {
  value: unknown;
  etag: string | null;
  at: number;
}

const l1 = new Map<string, Entry>();
const inflight = new Map<string, Promise<Entry>>();

export function normalizeUrl(input: string, origin = "https://jobsboard.dev"): string {
  const u = new URL(input, origin);
  const o = new URL(origin);
  u.protocol = "https:";
  u.host = o.host;
  u.hash = "";
  const keep = [...u.searchParams.entries()].filter(([k]) => !TRACKING.test(k));
  keep.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  u.search = new URLSearchParams(keep).toString();
  return u.toString();
}

export function clearL1(): void {
  l1.clear();
  inflight.clear();
}

export interface LoadOptions {
  origin: string;
  ctx?: { waitUntil(p: Promise<unknown>): void };
  now?: () => number;
  fetcher?: typeof fetch;
  cache?: Cache | null;
}

export class UpstreamError extends Error {
  constructor(public status: number, url: string) {
    super(`upstream ${status} for ${url}`);
  }
}

function defaultCache(): Cache | null {
  try {
    return (globalThis as unknown as { caches?: { default?: Cache } }).caches?.default ?? null;
  } catch {
    return null;
  }
}

async function fromL2(cache: Cache | null, key: string, now: number): Promise<Entry | null> {
  if (!cache) return null;
  const hit = await cache.match(key);
  if (!hit) return null;
  const stored = Number(hit.headers.get("x-stored-at") || 0);
  if (stored && now - stored > (L2_TTL_S + SWR_S) * 1000) return null;
  return { value: await hit.json(), etag: hit.headers.get("etag"), at: stored || now };
}

function toL2(cache: Cache | null, key: string, entry: Entry, opts: LoadOptions): void {
  if (!cache) return;
  const headers = new Headers({
    "content-type": "application/json",
    "cache-control": `public, max-age=${L2_TTL_S}, stale-while-revalidate=${SWR_S}`,
    "x-stored-at": String(entry.at),
  });
  if (entry.etag) headers.set("etag", entry.etag);
  const put = cache.put(key, new Response(JSON.stringify(entry.value), { headers }));
  if (opts.ctx) opts.ctx.waitUntil(put);
  else put.catch(() => undefined);
}

async function fromOrigin(key: string, opts: LoadOptions, stale: Entry | null): Promise<Entry> {
  const fetcher = opts.fetcher ?? fetch;
  const headers: Record<string, string> = { accept: "application/json" };
  if (stale?.etag) headers["if-none-match"] = stale.etag;
  const res = await fetcher(key, { headers, cf: { cacheTtl: L2_TTL_S } } as RequestInit);
  const now = (opts.now ?? Date.now)();
  if (res.status === 304 && stale) return { ...stale, at: now };
  if (!res.ok) throw new UpstreamError(res.status, key);
  return { value: await res.json(), etag: res.headers.get("etag"), at: now };
}

/** Load a static JSON document through L1 -> L2 -> origin. Serves stale data if the origin fails. */
export async function loadStaticJson<T = unknown>(path: string, opts: LoadOptions): Promise<T> {
  const key = normalizeUrl(path, opts.origin);
  const now = (opts.now ?? Date.now)();
  const cache = opts.cache === undefined ? defaultCache() : opts.cache;
  const mem = l1.get(key);
  if (mem && now - mem.at < L1_TTL_MS) return mem.value as T;

  const pending = inflight.get(key);
  if (pending) return (await pending).value as T;

  const work = (async (): Promise<Entry> => {
    const edge = await fromL2(cache, key, now).catch(() => null);
    if (edge && now - edge.at < L2_TTL_S * 1000) return edge;
    const stale = edge ?? mem ?? null;
    if (stale && edge && now - edge.at < (L2_TTL_S + SWR_S) * 1000) {
      // stale-while-revalidate: answer now, refresh in the background
      const refresh = fromOrigin(key, opts, stale).then((fresh) => {
        l1.set(key, fresh);
        toL2(cache, key, fresh, opts);
      }).catch(() => undefined);
      if (opts.ctx) opts.ctx.waitUntil(refresh);
      return stale;
    }
    try {
      const fresh = await fromOrigin(key, opts, stale);
      toL2(cache, key, fresh, opts);
      return fresh;
    } catch (err) {
      if (stale) return stale; // the origin is down: an older answer beats an error
      throw err;
    }
  })();
  inflight.set(key, work);
  try {
    const entry = await work;
    l1.set(key, entry);
    return entry.value as T;
  } finally {
    inflight.delete(key);
  }
}

/** Weak ETag for a response body, for If-None-Match on the Worker's own responses. */
export async function etagFor(body: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body));
  const hex = [...new Uint8Array(digest)].slice(0, 12).map((b) => b.toString(16).padStart(2, "0")).join("");
  return `W/"${hex}"`;
}

export function notModified(request: Request, etag: string, headers: HeadersInit = {}): Response | null {
  const inm = request.headers.get("if-none-match");
  if (!inm) return null;
  const tags = inm.split(",").map((t) => t.trim());
  if (tags.includes(etag) || tags.includes("*")) {
    const h = new Headers(headers);
    h.set("etag", etag);
    return new Response(null, { status: 304, headers: h });
  }
  return null;
}
