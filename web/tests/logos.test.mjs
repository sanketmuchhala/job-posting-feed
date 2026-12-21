// Board logos: same company key and tile colour as ingest/seo.py, and never a request for a missing logo.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { companyKey, hue, logoTile, setKnownLogos } from "../assets/js/logos.js";
import { jobRow } from "../assets/js/render.js";
import { NOW } from "./fixture.mjs";

test("company keys and tile colours match ingest/seo.py", () => {
  // Reference values printed by ingest.seo.slugify(slug, 80) and ingest.seo.hue(name).
  assert.equal(companyKey("ThinkingMachines"), "thinkingmachines");
  assert.equal(companyKey("mistral.ai"), "mistral-ai");
  assert.equal(companyKey("hadrian-automation"), "hadrian-automation");
  assert.deepEqual(["Stripe", "ŌURA", "Everpure", "1X Technologies"].map(hue), [83, 288, 332, 164]);
});

test("a listed logo renders as an image; anything else as an initial, never a broken image", () => {
  const doc = new JSDOM("").window.document;
  setKnownLogos(["stripe"]);
  const img = logoTile(doc, "Stripe", "stripe").querySelector("img");
  assert.equal(img.getAttribute("src"), "assets/logos/stripe.png");
  const other = logoTile(doc, "<Acme>", "acme");
  assert.equal(other.querySelector("img"), null);
  assert.equal(other.textContent, "A");
  assert.equal(other.style.getPropertyValue("--hue"), String(hue("<Acme>")));
  setKnownLogos([]);
});

test("every board row starts with the company logo", () => {
  const doc = new JSDOM("").window.document;
  setKnownLogos(["acme"]);
  const li = jobRow(doc, { title: "T", company: "Acme", company_slug: "acme", apply_url: "https://jobs.lever.co/a/1" }, NOW);
  assert.equal(li.firstElementChild.className, "job-logo");
  assert.equal(li.querySelector(".job-logo img").getAttribute("src"), "assets/logos/acme.png");
  setKnownLogos([]);
});

test("the committed logo index lists exactly the committed logo files", () => {
  const index = JSON.parse(readFileSync(new URL("../assets/logos/index.json", import.meta.url), "utf8"));
  assert.ok(index.length > 100);
  for (const key of index) readFileSync(new URL(`../assets/logos/${key}.png`, import.meta.url));
});
