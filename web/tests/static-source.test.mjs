import { test } from "node:test";
import assert from "node:assert/strict";
import { parseState } from "../assets/js/state.js";
import { createStaticSource } from "../assets/js/static-source.js";
import { NOW, makeData } from "./fixture.mjs";

const src = createStaticSource(makeData(), { now: () => NOW });
const run = (qs) => src.search(parseState(qs));
const titles = (b) => b.results.map((r) => r.title).sort();
const counts = (b, g) => Object.fromEntries(b.facets[g].map((f) => [f.value, f.count]));

test("AI + remote + past 7 days (same expectation as the API test)", async () => {
  const b = await run("?category=ai&work_mode=remote&posted_within=7");
  assert.deepEqual(titles(b), ["Machine Learning Engineer", "Senior Applied AI Engineer"]);
  assert.equal(b.meta.total, 2);
  assert.deepEqual(counts(b, "work_mode"), { remote: 2, hybrid: 1, onsite: 1 }); // disjunctive
  assert.deepEqual(counts(b, "category"), { ai: 2, "software-engineering": 1 });
});

test("OR within a group, AND across groups", async () => {
  const b = await run("?work_mode=remote,hybrid&category=data&category=ai&posted_within=7");
  assert.deepEqual(titles(b), ["Data Scientist", "Inference Engineer", "Machine Learning Engineer",
    "Senior Applied AI Engineer"]);
});

test("country matches any of a job's locations", async () => {
  assert.deepEqual(titles(await run("?country=GB")), ["Inference Engineer", "Senior Applied AI Engineer"]);
});

test("selected values stay visible with count 0", async () => {
  const b = await run("?work_mode=remote&country=JP");
  assert.deepEqual(b.facets.country.find((f) => f.value === "JP"), { value: "JP", count: 0, selected: true });
  assert.equal(b.meta.total, 0);
});

test("default shows CS roles only; status widens it", async () => {
  assert.ok(!titles(await run("")).includes("Account Executive"));
  assert.deepEqual(titles(await run("?status=uncategorized")), ["Chief of Staff"]);
  assert.equal((await run("?status=all")).meta.total, 10);
});

test("search needs every word; relevance puts title matches first", async () => {
  const b = await run("?q=engineer%20machine");
  assert.deepEqual(b.results.map((r) => r.id), ["j1", "j4"]);
  assert.equal((await run("?q=acme")).meta.total, 2);
});

test("salary filter and sort stay within one currency and period", async () => {
  const b = await run("?status=all&salary_currency=USD&salary_period=year&salary_min=160000&sort=salary_desc");
  assert.deepEqual(b.results.map((r) => r.id), ["j1", "j5"]);
  assert.deepEqual(titles(await run("?salary_currency=GBP&salary_period=year")), ["Inference Engineer"]);
  assert.equal((await run("?has_salary=true")).meta.total, 3);
});

test("pages are stable and complete", async () => {
  const all = await src.allMatches(parseState("?status=all"));
  assert.equal(all.length, 10);
  assert.equal(new Set(all.map((r) => r.id)).size, 10);
  assert.equal((await run("?page=99")).meta.page, 1);
});

test("old exports without the CS columns still load", async () => {
  const data = makeData();
  const keep = 11;
  data.columns = data.columns.slice(0, keep);
  data.jobs = data.jobs.map((r) => r.slice(0, keep));
  delete data.taxonomy;
  const b = await createStaticSource(data, { now: () => NOW }).search(parseState("?status=all"));
  assert.equal(b.meta.total, 10);
});

test("city filter is case-insensitive and its facet is disjunctive", async () => {
  const b = await run("?city=new%20york");
  assert.deepEqual(titles(b), ["Backend Engineer", "Data Scientist", "Inference Engineer"]);
  const city = Object.fromEntries(b.facets.city.map((f) => [f.value, f]));
  assert.equal(city["New York"].selected, true);
  assert.equal(city["San Francisco"].count, 1);
});

test("salary range uses overlap semantics", async () => {
  const base = "?status=all&salary_currency=USD&salary_period=year";
  assert.deepEqual(titles(await run(base + "&salary_max=160000")), ["Backend Engineer"]);
  assert.deepEqual(titles(await run(base + "&salary_min=165000&salary_max=185000")),
    ["Backend Engineer", "Machine Learning Engineer"]);
  assert.equal((await run(base + "&salary_min=171000&salary_max=179000")).meta.total, 0);
});

test("ingestion time is never used as a posting date", async () => {
  const data = makeData();
  const at = data.columns.indexOf("posted");
  data.jobs.find((r) => r[0] === "j5")[at] = ""; // Backend Engineer: no employer posting date
  const s = createStaticSource(data, { now: () => NOW });
  const recent = await s.search(parseState("?posted_within=7"));
  assert.ok(!recent.results.some((r) => r.id === "j5"));
  const all = await s.allMatches(parseState("?category=software-engineering&category=ai"));
  assert.equal(all.at(-1).id, "j5");
});
