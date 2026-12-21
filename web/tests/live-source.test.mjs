import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { createResilientSource } from "../assets/js/api.js";
import { start } from "../assets/js/app.js";
import { parseState } from "../assets/js/state.js";
import { NOW, makeData, packBoard } from "./fixture.mjs";

const result = (revision = 1) => ({ results: [], facets: {}, meta: {
  total: 0, pages: 0, page: 1, page_size: 25, data_revision: revision,
} });
const stat = (revision = 1) => ({ revision, stale: false, data_updated_at: NOW.toISOString(), health: "healthy" });

test("API error tries status then saved snapshot and recovers to live jobs", async () => {
  const calls = []; let down = true;
  const source = createResilientSource("https://api.example.test", async (url) => {
    calls.push(url);
    if (url.includes("/api/jobs")) return Response.json(down ? {} : result(), { status: down ? 503 : 200 });
    if (url.includes("/api/status")) return Response.json(stat());
    return Response.json(packBoard(makeData(), url.includes("/cs.json") ? "cs" : "other"));
  });
  await source.search(parseState("?category=ai"));
  assert.equal(source.kind, "static");
  assert.match(source.fallbackReason, /saved snapshot/);
  assert.deepEqual(calls.map(u => u.includes("/api/jobs") ? "jobs" : u.includes("/api/status") ? "status" : "snapshot"),
    ["jobs", "status", "snapshot"]);
  assert.equal(typeof source.allMatches, "function");
  down = false;
  await source.search(parseState(""));
  assert.equal(source.kind, "server"); assert.equal(source.allMatches, undefined);
});

test("400 is shown as invalid filters instead of falling back", async () => {
  let calls = 0;
  const source = createResilientSource("https://api.example.test", async () => {
    calls++; return Response.json({ details: ["invalid category"] }, { status: 400 });
  });
  await assert.rejects(source.search(parseState("")), /HTTP 400/);
  assert.equal(calls, 1);
});

test("cancelled navigation never falls back", async () => {
  const controller = new AbortController(); controller.abort();
  const source = createResilientSource("https://api.example.test", () => assert.fail("No request after abort"));
  await assert.rejects(source.search(parseState(""), controller.signal), { name: "AbortError" });
});

test("revision changes refresh current query without website deployment; hidden tabs pause", async () => {
  const dom = new JSDOM(readFileSync(new URL("../index.html", import.meta.url), "utf8"),
    { url: "https://example.test/?category=ai" });
  const win = dom.window, doc = win.document;
  let hidden = false, revision = 1, searches = 0;
  Object.defineProperty(doc, "hidden", { get: () => hidden });
  const source = { kind: "server", async search(state) {
    assert.deepEqual(state.filters.category, ["ai"]); searches++; return result(revision);
  }, async status() { return source.statusInfo = stat(revision); } };
  const app = start({ doc, win, source });
  try {
  await app.whenIdle(); await app.checkFreshness();
  const initial = searches;
  revision = 2; await app.checkFreshness();
  assert.equal(searches, initial + 1);
  hidden = true; revision = 3; await app.checkFreshness();
  assert.equal(searches, initial + 1);
  hidden = false; await app.checkFreshness();
  assert.equal(searches, initial + 2);
  assert.equal(win.location.search, "?category=ai");
  } finally { app.dispose(); win.close(); }
});

test("failed status plus saved snapshot failure is surfaced, not an empty success", async () => {
  const source = createResilientSource("https://api.example.test", async () => Response.json({}, { status: 503 }));
  await assert.rejects(source.search(parseState("")), /HTTP 503/);
});

test("page is refetched after a shrinking result set clamps it", async () => {
  const dom = new JSDOM(readFileSync(new URL("../index.html", import.meta.url), "utf8"),
    { url: "https://example.test/?page=5" });
  const seen = [];
  const source = { kind: "server", async search(state) {
    seen.push(state.page);
    const body = result(); body.meta.page = state.page; body.meta.pages = 1;
    return body;
  } };
  const app = start({ doc: dom.window.document, win: dom.window, source });
  try {
    await app.whenIdle();
    assert.deepEqual(seen, [5, 1]);
    assert.equal(app.getState().page, 1);
  } finally { app.dispose(); dom.window.close(); }
});
