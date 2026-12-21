// "I'm looking for" finder: pure state mapping, device memory, and the board wired to it (jsdom).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { start } from "../assets/js/app.js";
import { LEVEL_GROUPS, applyFinder, finderFromState, loadFinder, saveFinder } from "../assets/js/finder.js";
import { parseState } from "../assets/js/state.js";
import { createStaticSource } from "../assets/js/static-source.js";
import { NOW, makeData } from "./fixture.mjs";

const HTML = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));
async function until(cond, ms = 2000) {
  const end = Date.now() + ms;
  while (!cond()) { if (Date.now() > end) throw new Error("timed out"); await tick(5); }
}
const titles = (doc) => [...doc.querySelectorAll("#jobs .job-title")].map((n) => n.textContent).sort();

function memory(initial = {}) {
  const m = new Map(Object.entries(initial));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)),
    removeItem: (k) => m.delete(k), map: m };
}

function board(query = "", saved = null) {
  const dom = new JSDOM(HTML, { url: `https://example.test/${query}` });
  dom.window.scrollTo = () => {};
  if (saved) dom.window.localStorage.setItem("jobsboard-finder", JSON.stringify(saved));
  const source = createStaticSource(makeData(), { now: () => NOW });
  const app = start({ doc: dom.window.document, win: dom.window, source, now: () => NOW });
  return { dom, doc: dom.window.document, win: dom.window, app };
}

test("finder choices map to the same filters as the sidebar, and back", () => {
  const s = applyFinder(parseState(""), { role: "ai", level: "senior" });
  assert.deepEqual(s.filters.category, ["ai"]);
  assert.deepEqual(s.filters.seniority, ["senior"]);
  assert.deepEqual(finderFromState(s), { role: "ai", level: "senior" });
  const cleared = applyFinder(s, { role: "", level: "" });
  assert.deepEqual(cleared.filters.category, []);
  assert.deepEqual(cleared.filters.seniority, []);
});

test("mid level includes roles that state no level", () => {
  const s = applyFinder(parseState(""), { role: "", level: "mid" });
  assert.deepEqual([...s.filters.seniority].sort(), ["mid", "unknown"]);
  assert.equal(finderFromState(s).level, "mid");
});

test("sidebar combinations the finder cannot show read as custom and are left alone", () => {
  const s = parseState("?category=ai&category=data&seniority=senior&seniority=intern");
  assert.deepEqual(finderFromState(s), { role: "custom", level: "custom" });
  const kept = applyFinder(s, { role: "custom", level: "custom" });
  assert.deepEqual(kept.filters.category, ["ai", "data"]);
});

test("changing the role type drops specialties from the old one", () => {
  const s = parseState("?category=ai&subcategory=machine-learning-engineer");
  assert.deepEqual(applyFinder(s, { role: "data", level: "" }).filters.subcategory, []);
  assert.deepEqual(applyFinder(s, { role: "ai", level: "senior" }).filters.subcategory, ["machine-learning-engineer"]);
});

test("the choice is remembered, validated on load, and cleared with Any", () => {
  const store = memory();
  saveFinder(store, { role: "ai", level: "senior" });
  assert.deepEqual(loadFinder(store), { role: "ai", level: "senior" });
  saveFinder(store, { role: "", level: "" });
  assert.equal(loadFinder(store), null);
  assert.equal(loadFinder(memory({ "jobsboard-finder": '{"role":"<script>","level":"godlike"}' })), null);
  assert.equal(loadFinder(memory({ "jobsboard-finder": "not json" })), null);
  assert.equal(LEVEL_GROUPS.length, 6);
});

test("picking a role type and level filters the board and is saved", async () => {
  const { doc, win, app } = board();
  await app.whenIdle();
  await until(() => doc.querySelector('#pref-role option[value="ai"]'));
  doc.getElementById("pref-role").value = "ai";
  doc.getElementById("pref-role").dispatchEvent(new win.Event("change"));
  doc.getElementById("pref-level").value = "senior";
  doc.getElementById("pref-level").dispatchEvent(new win.Event("change"));
  await app.whenIdle();
  assert.deepEqual(titles(doc), ["Senior Applied AI Engineer"]);
  assert.match(win.location.search, /category=ai/);
  assert.match(win.location.search, /seniority=senior/);
  assert.deepEqual(JSON.parse(win.localStorage.getItem("jobsboard-finder")), { role: "ai", level: "senior" });
  app.dispose();
});

test("a bare visit opens the saved roles; a shared link wins over them", async () => {
  const saved = board("", { role: "ai", level: "senior" });
  await saved.app.whenIdle();
  assert.deepEqual(titles(saved.doc), ["Senior Applied AI Engineer"]);
  assert.equal(saved.doc.getElementById("pref-level").value, "senior");
  saved.app.dispose();

  const shared = board("?category=data", { role: "ai", level: "senior" });
  await shared.app.whenIdle();
  assert.deepEqual(titles(shared.doc), ["Data Scientist"]);
  shared.app.dispose();
});

test("the command bar is gone from the board", () => {
  const doc = new JSDOM(HTML).window.document;
  assert.equal(doc.querySelector(".quickbar"), null);
  assert.equal(doc.querySelector(".cmd"), null);
  assert.ok(doc.getElementById("pref-role") && doc.getElementById("pref-level"));
});
