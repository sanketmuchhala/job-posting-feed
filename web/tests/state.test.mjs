import { test } from "node:test";
import assert from "node:assert/strict";
import { activeCount, effectiveSort, parseState, toQuery, toggle, update } from "../assets/js/state.js";

test("repeated keys and commas both mean multi-select; output is canonical", () => {
  const s = parseState("?work_mode=remote,hybrid&work_mode=remote&category=ai&country=us&company=Stripe");
  assert.deepEqual(s.filters.work_mode, ["remote", "hybrid"]);
  assert.deepEqual(s.filters.country, ["US"]);
  assert.deepEqual(s.filters.company, ["stripe"]);
  assert.equal(toQuery(s), "category=ai&work_mode=remote&work_mode=hybrid&country=US&company=stripe");
});

test("round trip keeps every supported field", () => {
  const qs = "q=rust&category=ai&subcategory=ml-ops-engineer&seniority=senior&status=all&posted_within=7"
    + "&has_salary=true&salary_currency=USD&salary_period=year&salary_min=150000&sort=salary_desc&page=3";
  assert.equal(toQuery(parseState(qs)), qs);
});

test("invalid values are dropped instead of breaking the page", () => {
  const s = parseState("?work_mode=moon&country=USA&seniority=god&status=x&page=-2&posted_within=999&sort=x"
    + "&category=<script>&company=../../etc");
  assert.equal(toQuery(s), "");
});

test("combinations the server would reject are cleaned", () => {
  assert.equal(parseState("?sort=relevance").sort, null);
  assert.equal(parseState("?sort=salary_desc").sort, null);
  assert.equal(parseState("?salary_min=100000").salary_min, null);
  assert.equal(effectiveSort(parseState("?q=go")), "relevance");
  assert.equal(effectiveSort(parseState("")), "newest");
});

test("links shared before the CS filters still work", () => {
  const s = parseState("?type=internship&work=on%20site&posted=7&state=CA");
  assert.equal(toQuery(s), "seniority=intern&work_mode=onsite&country=US&posted_within=7");
});

test("toggling and other changes reset to page 1; paging does not", () => {
  const s = parseState("?category=ai&page=4");
  assert.equal(toggle(s, "work_mode", "remote").page, 1);
  assert.equal(update(s, { posted_within: 7 }).page, 1);
  assert.equal(update(s, { page: 5 }).page, 5);
  const off = toggle(s, "category", "ai");
  assert.deepEqual(off.filters.category, []);
  assert.equal(activeCount(toggle(s, "visa", "yes")), 2);
});

test("the API brief's spellings open the same view", () => {
  assert.equal(toQuery(parseState("?category=ai&remote=true&posted_within=7d")),
    "category=ai&work_mode=remote&posted_within=7");
  assert.equal(toQuery(parseState("?category=cybersecurity&posted_within=24h")), "category=cybersecurity&posted_within=1");
  assert.equal(toQuery(parseState("?seniority=new-grad&visa_sponsorship=yes")), "seniority=entry&visa=yes");
  assert.equal(toQuery(parseState("?salary_min=120000&currency=USD&salary_period=annual")),
    "salary_currency=USD&salary_period=year&salary_min=120000");
});
