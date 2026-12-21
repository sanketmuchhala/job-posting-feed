// The filters inside #board-form: a complete declarative WebMCP tool, kept in step with the sidebar both ways.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { start } from "../assets/js/app.js";
import { SEVERAL, fieldsFromState, stateFromFields } from "../assets/js/quickfilters.js";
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

function board(query = "") {
  const dom = new JSDOM(HTML, { url: `https://example.test/${query}` });
  dom.window.scrollTo = () => {};
  const source = createStaticSource(makeData(), { now: () => NOW });
  const app = start({ doc: dom.window.document, win: dom.window, source, now: () => NOW });
  return { doc: dom.window.document, win: dom.window, app };
}

test("every named field of the form maps to state and back", () => {
  const s = parseState("?category=ai&seniority=senior&work_mode=remote&visa=yes&posted_within=7&hide_stalled=true");
  assert.deepEqual(fieldsFromState(s), { category: "ai", seniority: "senior", work_mode: "remote", visa: "yes",
    posted_within: "7", hide_stalled: true });
  const cleared = stateFromFields(s, { category: "", seniority: "", work_mode: "", visa: "", posted_within: "",
    hide_stalled: false });
  assert.deepEqual(fieldsFromState(cleared), { category: "", seniority: "", work_mode: "", visa: "", posted_within: "",
    hide_stalled: false });
});

test("several sidebar values show as Several and are kept until a value is picked", () => {
  const s = parseState("?work_mode=remote&work_mode=hybrid&category=ai&subcategory=applied-ai-engineer");
  assert.equal(fieldsFromState(s).work_mode, SEVERAL);
  assert.deepEqual(stateFromFields(s, { work_mode: SEVERAL }).filters.work_mode, ["remote", "hybrid"]);
  assert.deepEqual(stateFromFields(s, { work_mode: "onsite" }).filters.work_mode, ["onsite"]);
  // same category: specialties stay; a new category drops them
  assert.deepEqual(stateFromFields(s, { category: "ai" }).filters.subcategory, ["applied-ai-engineer"]);
  assert.deepEqual(stateFromFields(s, { category: "data" }).filters.subcategory, []);
});

test("values an agent invents are ignored, not applied", () => {
  const s = parseState("?visa=yes&posted_within=7");
  const next = stateFromFields(s, { visa: "maybe", seniority: "wizard", category: "AI/ML!", posted_within: "5",
    work_mode: "remote" });
  assert.deepEqual(next.filters.visa, ["yes"]);
  assert.deepEqual(next.filters.seniority, []);
  assert.deepEqual(next.filters.category, []);
  assert.equal(next.posted_within, 7);
  assert.deepEqual(next.filters.work_mode, ["remote"]);
});

test("the form holds a described control for every filter an agent needs", () => {
  const doc = new JSDOM(HTML).window.document;
  const form = doc.getElementById("board-form");
  const named = [...form.elements].filter((e) => e.name);
  assert.deepEqual(named.map((e) => e.name).sort(),
    ["category", "hide_stalled", "posted_within", "q", "seniority", "sort", "visa", "work_mode"]);
  for (const e of named) {
    const d = e.getAttribute("toolparamdescription") || "";
    assert.ok(d.length > 0 && d.length <= 150, `${e.name}: ${d.length} chars`);
  }
});

test("an agent filling the form and submitting it filters the board and the URL", async () => {
  const { doc, win, app } = board();
  await app.whenIdle();
  const form = doc.getElementById("board-form");
  form.elements.namedItem("work_mode").value = "hybrid";
  form.elements.namedItem("visa").value = "conditional";
  form.dispatchEvent(new win.Event("submit", { cancelable: true }));
  await app.whenIdle();
  assert.deepEqual(titles(doc), ["Data Scientist"]);
  assert.match(win.location.search, /work_mode=hybrid/);
  assert.match(win.location.search, /visa=conditional/);
  // and the sidebar shows the same selection
  assert.equal(doc.querySelector('#facets input[data-group="work_mode"][value="hybrid"]').checked, true);
  app.dispose();
});

test("a quick filter applies at once, and sidebar or URL changes show in the quick filters", async () => {
  const { doc, win, app } = board("?seniority=entry");
  await app.whenIdle();
  assert.equal(doc.getElementById("qf-seniority").value, "entry");
  assert.deepEqual(titles(doc), ["Frontend Engineer <img src=x onerror=alert(1)>"]);

  const level = doc.getElementById("qf-seniority");
  level.value = "";
  level.dispatchEvent(new win.Event("change"));
  await app.whenIdle();
  assert.doesNotMatch(win.location.search, /seniority/);

  const posted = doc.getElementById("qf-posted_within");
  posted.value = "1";
  posted.dispatchEvent(new win.Event("change"));
  await app.whenIdle();
  assert.match(win.location.search, /posted_within=1/);
  assert.equal(doc.querySelector('#facets input[name="posted_within"][value="1"]').checked, true);

  // sidebar -> quick filters
  await until(() => doc.querySelector('#facets input[data-group="work_mode"][value="remote"]'));
  const remote = doc.querySelector('#facets input[data-group="work_mode"][value="remote"]');
  remote.checked = true;
  remote.dispatchEvent(new win.Event("change", { bubbles: true }));
  await app.whenIdle();
  assert.equal(doc.getElementById("qf-work_mode").value, "remote");
  const onsite = doc.querySelector('#facets input[data-group="work_mode"][value="onsite"]');
  onsite.checked = true;
  onsite.dispatchEvent(new win.Event("change", { bubbles: true }));
  await app.whenIdle();
  assert.equal(doc.getElementById("qf-work_mode").value, SEVERAL);

  doc.getElementById("hide_stalled").click();
  await app.whenIdle();
  assert.equal(doc.getElementById("qf-hide_stalled").checked, true);
  app.dispose();
});

test("category options come from the facet counts", async () => {
  const { doc, app } = board();
  await app.whenIdle();
  await until(() => doc.querySelector('#qf-category option[value="ai"]'));
  assert.match(doc.querySelector('#qf-category option[value="ai"]').textContent, /\(\d+\)/);
  app.dispose();
});
