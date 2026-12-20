// Test doubles: an in-memory origin (fetch) and Cache API, so tests run in plain Node with no network.
export class MemoryCache {
  store = new Map<string, Response>();
  async match(key: RequestInfo | URL): Promise<Response | undefined> {
    const r = this.store.get(String(key));
    return r ? r.clone() : undefined;
  }
  async put(key: RequestInfo | URL, res: Response): Promise<void> {
    this.store.set(String(key), res.clone());
  }
  async delete(key: RequestInfo | URL): Promise<boolean> {
    return this.store.delete(String(key));
  }
}

export interface Origin {
  files: Record<string, unknown>;
  calls: { url: string; headers: Record<string, string> }[];
  status?: number;
  etags?: Record<string, string>;
}

export function origin(files: Record<string, unknown>, etags: Record<string, string> = {}): Origin {
  return { files, calls: [], etags };
}

export function fetcherFor(o: Origin): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const headers = Object.fromEntries(new Headers(init?.headers).entries());
    o.calls.push({ url: url.toString(), headers });
    if (o.status) return new Response("down", { status: o.status });
    const body = o.files[url.pathname];
    if (body === undefined) return new Response("not found", { status: 404 });
    const etag = o.etags?.[url.pathname];
    if (etag && headers["if-none-match"] === etag) return new Response(null, { status: 304 });
    return new Response(JSON.stringify(body), {
      headers: { "content-type": "application/json", ...(etag ? { etag } : {}) },
    });
  }) as typeof fetch;
}

export function ctx(): ExecutionContext & { waits: Promise<unknown>[] } {
  const waits: Promise<unknown>[] = [];
  return { waits, waitUntil: (p: Promise<unknown>) => waits.push(p), passThroughOnException: () => undefined,
    props: {} } as unknown as ExecutionContext & { waits: Promise<unknown>[] };
}

/** Install the fake origin and Cache API as the Worker's globals. */
export function installGlobals(o: Origin): MemoryCache {
  const cache = new MemoryCache();
  (globalThis as unknown as { caches: unknown }).caches = { default: cache };
  globalThis.fetch = fetcherFor(o);
  return cache;
}
