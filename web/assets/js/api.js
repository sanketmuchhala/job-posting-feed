// Where results come from. With API_BASE set (web/config.js) every change is a GET to {API_BASE}/api/jobs
// with the page's own query string. Without it, the board downloads data/board/cs.json once (and
// data/board/other.json only for non-CS views) and uses the labelled client-side fallback in static-source.js.

import { toQuery } from "./state.js";
import { decodeBoard } from "./board-data.js";
import { createStaticSource } from "./static-source.js";

export class SourceError extends Error {
  constructor(message, details) {
    super(message);
    this.name = "SourceError";
    this.details = details || [];
  }
}

// Only same-origin paths or https URLs are accepted; anything else falls back to the static data.
export function safeApiBase(base) {
  if (typeof base !== "string" || !base.trim()) return "";
  const b = base.trim().replace(/\/+$/, "");
  if (b.startsWith("/") && !b.startsWith("//")) return b;
  try {
    const u = new URL(b);
    return u.protocol === "https:" && !u.username && !u.password ? b : "";
  } catch {
    return "";
  }
}

export function createServerSource(apiBase, fetchImpl = globalThis.fetch.bind(globalThis)) {
  const base = safeApiBase(apiBase);
  if (!base) throw new SourceError("API_BASE must be an https URL or a same-origin path");
  return {
    kind: "server",
    async search(state, signal) {
      const qs = toQuery(state);
      const res = await fetchImpl(`${base}/api/jobs${qs ? "?" + qs : ""}`, {
        signal, headers: { Accept: "application/json" }, credentials: "omit",
      });
      let body = null;
      try { body = await res.json(); } catch { /* not JSON */ }
      if (!res.ok) {
        const error = new SourceError(`HTTP ${res.status}`, body && body.details);
        error.status = res.status; throw error;
      }
      if (!body || !Array.isArray(body.results) || !body.meta) throw new SourceError("unexpected response");
      return body;
    },
  };
}

export function createLazyStaticSource(url, fetchImpl = globalThis.fetch.bind(globalThis), opts = {}) {
  let ready = null;
  const load = () => {
    if (!ready) {
      ready = fetchImpl(url, { cache: "no-cache", credentials: "omit", signal: AbortSignal.timeout(8000) }).then((r) => {
        if (!r.ok) throw new SourceError(`HTTP ${r.status}`);
        return r.json();
      }).then((data) => createStaticSource(data, opts));
      ready.catch(() => { ready = null; }); // allow a retry after a failed download
    }
    return ready;
  };
  const source = {
    kind: "static",
    async search(state, signal) {
      const s = await load();
      if (signal && signal.aborted) throw new DOMException("aborted", "AbortError");
      source.generatedAt = s.generatedAt;
      source.counts = s.counts;
      return s.search(state);
    },
    async allMatches(state) {
      return (await load()).allMatches(state);
    },
  };
  return source;
}

// The homepage's snapshot: data/board/cs.json (CS roles, the default "Show") first; data/board/other.json
// (non-CS, uncategorized, pending) only once a view asks for those. Both decode to the data/jobs.json shape,
// which stays the public export but is no longer downloaded by the board (2.5 MB gzipped for every visit).
export function createBoardSource(fetchImpl = globalThis.fetch.bind(globalThis), opts = {}) {
  const base = opts.base || "data/board/";
  let cs = null, all = null;
  const get = (name) => fetchImpl(`${base}${name}.json`, {
    cache: "no-cache", credentials: "omit", signal: AbortSignal.timeout(opts.timeoutMs || 8000),
  }).then((r) => {
    if (!r.ok) throw new SourceError(`HTTP ${r.status}`);
    return r.json();
  }).then(decodeBoard);
  const loadCs = () => {
    if (!cs) {
      cs = get("cs").then((data) => ({ data, source: createStaticSource(data, opts) }));
      cs.catch(() => { cs = null; });  // allow a retry after a failed download
    }
    return cs;
  };
  const loadAll = () => {
    if (!all) {
      all = Promise.all([loadCs(), get("other")]).then(([c, other]) =>
        createStaticSource({ ...c.data, jobs: c.data.jobs.concat(other.jobs) }, opts));
      all.catch(() => { all = null; });
    }
    return all;
  };
  const pick = async (state) => (state.status === "classified" ? (await loadCs()).source : loadAll());
  const source = {
    kind: "static",
    loaded: () => ({ cs: cs !== null, other: all !== null }),
    async search(state, signal) {
      const s = await pick(state);
      if (signal && signal.aborted) throw new DOMException("aborted", "AbortError");
      source.generatedAt = s.generatedAt;
      source.counts = s.counts;
      return s.search(state);
    },
    async allMatches(state) {
      return (await pick(state)).allMatches(state);
    },
  };
  return source;
}

export function chooseSource(config, fetchImpl) {
  const base = safeApiBase(config && config.API_BASE);
  return base ? createResilientSource(base, fetchImpl) : createBoardSource(fetchImpl);
}

// API results first; status diagnoses failures/freshness, never substitutes metadata
// for job rows. A snapshot fallback is explicitly stale and retains its own date.
export function createResilientSource(apiBase, fetchImpl = globalThis.fetch.bind(globalThis), timeoutMs = 8000) {
  const server = createServerSource(apiBase, fetchImpl);
  const snapshot = createBoardSource(fetchImpl);
  const source = {
    kind: "server", statusInfo: null, fallbackReason: "",
    async status(signal) {
      const res = await fetchImpl(`${safeApiBase(apiBase)}/api/status`, {
        signal, cache: "no-cache", credentials: "omit", headers: { Accept: "application/json" },
      });
      if (!res.ok) throw new SourceError(`HTTP ${res.status}`);
      const body = await res.json();
      if (!body || !Number.isInteger(body.revision) || typeof body.stale !== "boolean")
        throw new SourceError("unexpected status response");
      source.statusInfo = body;
      return body;
    },
    async search(state, signal) {
      const controller = new AbortController();
      const abort = () => controller.abort();
      if (signal?.aborted) throw new DOMException("aborted", "AbortError");
      signal?.addEventListener("abort", abort, { once: true });
      const timer = setTimeout(abort, timeoutMs);
      try {
        const body = await server.search(state, controller.signal);
        source.kind = "server"; source.fallbackReason = "";
        delete source.allMatches; source.counts = null;
        return body;
      } catch (error) {
        if (signal?.aborted) throw new DOMException("aborted", "AbortError");
        // Invalid filters should stay visible as errors, not different snapshot results.
        if (error.status === 400) throw error;
        try {
          const statusController = new AbortController();
          const statusTimer = setTimeout(() => statusController.abort(), Math.min(timeoutMs, 3000));
          try { await source.status(statusController.signal); } finally { clearTimeout(statusTimer); }
        } catch { source.statusInfo = null; }
        if (signal?.aborted) throw new DOMException("aborted", "AbortError");
        const body = await snapshot.search(state, signal);
        source.kind = "static";
        source.allMatches = (state) => snapshot.allMatches(state);
        source.fallbackReason = "Live jobs API unavailable. Showing a saved snapshot; results may be stale.";
        source.generatedAt = snapshot.generatedAt;
        source.counts = snapshot.counts;
        return body;
      } finally {
        clearTimeout(timer);
        signal?.removeEventListener("abort", abort);
      }
    },
  };
  return source;
}
