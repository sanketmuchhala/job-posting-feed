// DOM tests under jsdom (no headless browser). They load the real web/index.html and drive the board.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { createServerSource, safeApiBase } from "../assets/js/api.js";
import { start } from "../assets/js/app.js";
import { jobRow, pagePath, salaryText, safeUrl } from "../assets/js/render.js";
import { createStaticSource } from "../assets/js/static-source.js";
import { NOW, makeData } from "./fixture.mjs";

const HTML = readFileSync(new URL("../index.html", import.meta.url), "utf8");

function page(query = "", source = createStaticSource(makeData(), { now: () => NOW })) {
  const dom = new JSDOM(HTML, { url: `https://example.test/jobboard/${query}` });
  dom.window.scrollTo = () => {};
  const app = start({ doc: dom.window.document, win: dom.window, source, now: () => NOW });
  return { dom, doc: dom.window.document, win: dom.window, app };
}
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));
async function until(cond, ms = 2000) { // jsdom runs history traversal asynchronously
  const end = Date.now() + ms;
  while (!cond()) { if (Date.now() > end) throw new Error("timed out"); await tick(5); }
}
const titles = (doc) => [...doc.querySelectorAll("#jobs .job-title")].map((n) => n.textContent).sort();

test("hostile titles render as text, never as markup", () => {
  const doc = new JSDOM("").window.document;
  const li = jobRow(doc, { title: "<img src=x onerror=alert(1)>", company: "<b>x</b>", location: "",
    apply_url: "https://jobs.lever.co/a/1" }, NOW);
  assert.equal(li.querySelector("img"), null);
  assert.equal(li.querySelector("b"), null);
  assert.equal(li.querySelector(".job-title").textContent, "<img src=x onerror=alert(1)>");
});

test("the title opens the role's own page; Apply still goes to the employer", () => {
  const doc = new JSDOM("").window.document;
  const li = jobRow(doc, { title: "T", company: "C", apply_url: "https://jobs.lever.co/a/1",
    page: "/jobs/acme/backend-engineer-1a2b3c4d/" }, NOW);
  const title = li.querySelector(".job-title a");
  assert.equal(title.getAttribute("href"), "/jobs/acme/backend-engineer-1a2b3c4d/");
  assert.equal(title.getAttribute("target"), null);
  const apply = li.querySelector("a.apply");
  assert.equal(apply.getAttribute("href"), "https://jobs.lever.co/a/1");
  assert.equal(apply.getAttribute("target"), "_blank");
  const noPage = jobRow(doc, { title: "T", company: "C", apply_url: "https://jobs.lever.co/a/1" }, NOW);
  assert.equal(noPage.querySelector(".job-title a").getAttribute("href"), "https://jobs.lever.co/a/1");
});

test("only same-site /jobs/ paths are used as role pages", () => {
  assert.equal(pagePath("/jobs/acme/backend-engineer-1a2b3c4d/"), "/jobs/acme/backend-engineer-1a2b3c4d/");
  for (const bad of ["https://evil.example/jobs/a/b/", "//evil.example/jobs/a/b/", "javascript:alert(1)",
    "/jobs/../x/", "/jobs/a/b", "/other/a/b/", "", null, 5]) {
    assert.equal(pagePath(bad), null, String(bad));
  }
});

test("only https apply links are rendered", () => {
  for (const bad of ["javascript:alert(1)", "http://jobs.lever.co/a/1", "data:text/html,x", "//evil.example",
    "https://user:pw@evil.example/", "", null]) {
    assert.equal(safeUrl(bad), null, String(bad));
    const doc = new JSDOM("").window.document;
    const li = jobRow(doc, { title: "T", company: "C", apply_url: bad }, NOW);
    assert.equal(li.querySelectorAll("a").length, 0, String(bad));
  }
});

test("salary text never mixes currencies", () => {
  assert.equal(salaryText({ min: 180000, max: 220000, currency: "USD", period: "year" }), "$180K–$220K / yr");
  assert.equal(salaryText({ min: 120000, max: 150000, currency: "GBP", period: "year" }), "£120K–£150K GBP / yr");
  assert.equal(salaryText(null), "");
});

test("API_BASE accepts only https or same-origin paths", () => {
  assert.equal(safeApiBase("https://api.example.com/"), "https://api.example.com");
  assert.equal(safeApiBase("/jobboard"), "/jobboard");
  for (const bad of ["http://api.example.com", "javascript:alert(1)", "//evil.example", "https://u:p@x.example", ""]) {
    assert.equal(safeApiBase(bad), "", bad);
  }
});

test("URL drives the first render, including facets, chips and controls", async () => {
  const { doc, app } = page("?category=ai&work_mode=remote&posted_within=7");
  await app.whenIdle();
  assert.deepEqual(titles(doc), ["Machine Learning Engineer", "Senior Applied AI Engineer"]);
  assert.equal(doc.getElementById("result-count").textContent, "2 jobs");
  const remote = doc.querySelector('input[data-group="work_mode"][value="remote"]');
  assert.ok(remote.checked);
  assert.equal(doc.querySelector('input[name="posted_within"][value="7"]').checked, true);
  const chips = [...doc.querySelectorAll("#chips .chip")].map((c) => c.textContent.replace("×", ""));
  assert.deepEqual(chips, ["AI & Machine Learning", "Remote", "Past 7 days"]);
  assert.equal(doc.getElementById("filter-count").textContent, "3");
  assert.equal(doc.getElementById("source-note").hidden, false); // static fallback is labelled
});

test("clicking a facet updates the URL and results; Back restores the previous view", async () => {
  const { doc, win, app } = page("?category=ai");
  await app.whenIdle();
  const hybrid = doc.querySelector('input[data-group="work_mode"][value="hybrid"]');
  hybrid.checked = true;
  hybrid.dispatchEvent(new win.Event("change", { bubbles: true }));
  await app.whenIdle();
  assert.equal(win.location.search, "?category=ai&work_mode=hybrid");
  assert.deepEqual(titles(doc), ["Inference Engineer"]);
  win.history.back();
  await until(() => win.location.search === "?category=ai");
  await tick(0);
  await app.whenIdle();
  assert.equal(win.location.search, "?category=ai");
  assert.equal(titles(doc).length, 5); // j1 j2 j3 j4 j8
  assert.equal(doc.querySelector('input[data-group="work_mode"][value="hybrid"]').checked, false);
});

test("removing a chip and Clear all", async () => {
  const { doc, win, app } = page("?category=ai&visa=yes");
  await app.whenIdle();
  doc.querySelector('#chips .chip[data-group="visa"]').click();
  await app.whenIdle();
  assert.equal(win.location.search, "?category=ai");
  doc.getElementById("clear-all").click();
  await app.whenIdle();
  assert.equal(win.location.search, "");
  assert.equal(doc.getElementById("chips").hidden, true);
});

test("subcategories depend on the chosen category", async () => {
  const { doc, app } = page("?category=software-engineering&status=all");
  await app.whenIdle();
  const subs = [...doc.querySelectorAll('input[data-group="subcategory"]')].map((i) => i.value).sort();
  assert.deepEqual(subs, ["backend-engineer", "frontend-engineer"]);
  const none = page("");
  await none.app.whenIdle();
  assert.equal(none.doc.querySelectorAll('input[data-group="subcategory"]').length, 0);
});

test("debounced search replaces history instead of pushing", async () => {
  const { doc, win, app } = page("");
  await app.whenIdle();
  const before = win.history.length;
  const q = doc.getElementById("q");
  q.value = "backend";
  q.dispatchEvent(new win.Event("input"));
  await tick(300);
  await app.whenIdle();
  assert.equal(win.location.search, "?q=backend");
  assert.equal(win.history.length, before);
  assert.deepEqual(titles(doc), ["Backend Engineer"]);
  assert.equal(doc.getElementById("sort").value, "relevance");
});

test("a slow older response never overwrites a newer one", async () => {
  const data = createStaticSource(makeData(), { now: () => NOW });
  let calls = 0;
  const source = { kind: "server", async search(state) {
    const n = ++calls;
    const body = await data.search(state);
    if (n === 2) await tick(80); // the first click's response arrives last
    return body;
  } };
  const { doc, win, app } = page("", source);
  await app.whenIdle();
  const box = (v) => doc.querySelector(`input[data-group="work_mode"][value="${v}"]`);
  box("hybrid").dispatchEvent(new win.Event("change", { bubbles: true }));
  box("hybrid").checked = true;
  await tick(5);
  box("onsite").checked = true;
  box("onsite").dispatchEvent(new win.Event("change", { bubbles: true }));
  await tick(120);
  assert.equal(win.location.search, "?work_mode=hybrid&work_mode=onsite");
  assert.deepEqual(titles(doc), ["AI Research Scientist", "Data Scientist", "Frontend Engineer <img src=x onerror=alert(1)>",
    "Inference Engineer"]);
});

test("server source sends the page's query string and surfaces 400 details", async () => {
  const seen = [];
  const fetchImpl = async (url, opts) => {
    seen.push([url, opts.credentials]);
    if (url.includes("visa=")) return new Response(JSON.stringify({ error: "invalid parameters", details: ["boom"] }), { status: 400 });
    return new Response(JSON.stringify({ results: [], meta: { total: 0, page: 1, page_size: 25, pages: 0 }, facets: {} }));
  };
  const src = createServerSource("https://api.example.com", fetchImpl);
  const { doc, win, app } = page("?category=ai&work_mode=remote", src);
  await app.whenIdle();
  assert.deepEqual(seen[0], ["https://api.example.com/api/jobs?category=ai&work_mode=remote", "omit"]);
  assert.equal(doc.getElementById("source-note").hidden, true);
  assert.equal(doc.getElementById("export").hidden, true);
  win.history.replaceState(null, "", "?visa=yes");
  win.dispatchEvent(new win.PopStateEvent("popstate"));
  await app.whenIdle();
  assert.match(doc.getElementById("jobs").textContent, /could not be loaded \(boom\)/);
});

test("mobile drawer opens, closes on Escape and reports aria-expanded", async () => {
  const { doc, win, app } = page("");
  await app.whenIdle();
  const btn = doc.getElementById("filters-toggle");
  btn.click();
  assert.ok(doc.body.classList.contains("drawer-open"));
  assert.equal(btn.getAttribute("aria-expanded"), "true");
  doc.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape" }));
  assert.ok(!doc.body.classList.contains("drawer-open"));
  assert.equal(btn.getAttribute("aria-expanded"), "false");
});

test("errors show a Retry control that reloads", async () => {
  const data = createStaticSource(makeData(), { now: () => NOW });
  let fail = true;
  const source = { kind: "server", async search(state) { if (fail) throw new Error("down"); return data.search(state); } };
  const { doc, app } = page("", source);
  await app.whenIdle();
  const retry = doc.querySelector("#jobs .retry");
  assert.ok(retry, "retry button rendered");
  assert.match(doc.getElementById("result-count").textContent, /Could not load/);
  fail = false;
  retry.click();
  await app.whenIdle();
  assert.ok(doc.querySelectorAll("#jobs .job").length > 0);
});

test("city group and salary range controls are wired to the URL", async () => {
  const { doc, win, app } = page("?status=all&salary_currency=USD&salary_period=year");
  await app.whenIdle();
  const ny = doc.querySelector('input[data-group="city"][value="New York"]');
  ny.checked = true;
  ny.dispatchEvent(new win.Event("change", { bubbles: true }));
  await app.whenIdle();
  const max = doc.getElementById("salary_max");
  assert.equal(max.disabled, false);
  max.value = "160000";
  max.dispatchEvent(new win.Event("change", { bubbles: true }));
  await app.whenIdle();
  assert.equal(win.location.search,
    "?city=New+York&status=all&salary_currency=USD&salary_period=year&salary_max=160000");
  assert.deepEqual(titles(doc), ["Backend Engineer"]);
});
