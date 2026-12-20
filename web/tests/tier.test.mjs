// Observational longevity badges and the "hide evergreen / recycled" filter.
import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { jobRow } from "../assets/js/render.js";
import { parseState, toQuery } from "../assets/js/state.js";
import { createStaticSource } from "../assets/js/static-source.js";
import { STALE_TIP, tierFor } from "../assets/js/tier.js";
import { NOW, makeData } from "./fixture.mjs";

const ago = (d) => new Date(NOW.getTime() - d * 86400000).toISOString();

test("tiers follow the pipeline's thresholds", () => {
  const t = (days, reposts = 0) => tierFor({ first_seen_at: ago(days), repost_count_90d: reposts }, NOW);
  assert.equal(t(0), "fresh");
  assert.equal(t(7), "fresh");
  assert.equal(t(3, 1), "active");
  assert.equal(t(30, 1), "active");
  assert.equal(t(31), "extended");
  assert.equal(t(10, 2), "extended");
  assert.equal(t(61), "evergreen_or_stalled");
  assert.equal(t(2, 3), "evergreen_or_stalled");
  assert.equal(tierFor({ posted_at: ago(40), first_seen_at: ago(1) }, NOW), "extended"); // ATS date is earlier
  assert.equal(tierFor({}, NOW), null);
});

test("job rows carry a badge with the observational tooltip and no accusatory wording", () => {
  const doc = new JSDOM("").window.document;
  const li = jobRow(doc, { title: "SRE", company: "Acme", location: "", apply_url: "https://jobs.lever.co/a/1",
    first_seen_at: ago(90), repost_count_90d: 4 }, NOW);
  const badge = li.querySelector(".pill-tier");
  assert.equal(badge.textContent, "Evergreen / Recycled");
  assert.ok(badge.title.startsWith(STALE_TIP) && badge.title.includes("Reposted 4×"));
  assert.doesNotMatch(li.textContent.toLowerCase(), /fake|scam|ghost/);
});

test("hide_stalled round-trips through the URL and filters the static source", async () => {
  const s = parseState("?hide_stalled=true");
  assert.equal(s.hide_stalled, true);
  assert.match(toQuery(s), /hide_stalled=true/);
  assert.equal(parseState("?hide_stalled=nope").hide_stalled, false);
  const data = makeData();
  const at = data.columns.length;
  data.columns.push("reposts");
  for (const r of data.jobs) r[at] = r[0] === "j5" ? 3 : 0; // j5 was reposted 3 times
  const src = createStaticSource(data, { now: () => NOW });
  const all = await src.search(parseState("?status=all"));
  const kept = await src.search(parseState("?status=all&hide_stalled=true"));
  assert.ok(all.results.some((r) => r.id === "j5"));
  assert.ok(!kept.results.some((r) => r.id === "j5"));
  assert.equal(kept.results.length, all.results.length - 1);
  assert.equal(all.results.find((r) => r.id === "j5").repost_count_90d, 3);
});
