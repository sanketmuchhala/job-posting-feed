// CLIENT-SIDE FALLBACK, not server-side search. Used only while no API host is configured (web/config.js).
// It filters the exported data/jobs.json in the browser with the same rules as /api/jobs and returns the
// same response shape ({results, meta, facets}). Differences from the server, by design:
//   - search matches title, company and location only (the export has no descriptions), every word must appear;
//   - relevance = all words in the title first, then newest;
//   - dates are compared by day (the export keeps posting dates, not times);
//   - jobs without an employer posting date never match "posted within" and sort last (the ingestion time
//     is never used as a posting date).
// Facets are disjunctive: each group is counted with every other filter applied but not its own.

import { MULTI, PAGE_SIZE, effectiveSort } from "./state.js";
import { tierFor } from "./tier.js";

const FACET_LIMIT = { company: 100, country: 60, city: 100 };
const DEFAULT_LIMIT = 500;

export function loadJobs(data) {
  const at = {};
  data.columns.forEach((c, i) => { at[c] = i; });
  const has = (c) => c in at;
  return data.jobs.map((r) => {
    const posted = r[at.posted] || null;
    const j = {
      id: r[at.id], title: r[at.title] || "", company: r[at.company] || "", location: r[at.location] || "",
      apply_url: r[at.url], ats: r[at.ats], posted_at: r[at.posted] || null, first_seen_at: r[at.first_seen],
      day: posted,
      category: has("category") ? r[at.category] : null,
      subcategory: has("subcategory") ? r[at.subcategory] : null,
      seniority: has("seniority") ? r[at.seniority] : "unknown",
      work_mode: has("work_mode") ? r[at.work_mode] : "unknown",
      countries: has("countries") ? r[at.countries] || [] : [],
      cities: has("cities") ? r[at.cities] || [] : [],
      remote_scope: has("remote_scope") ? r[at.remote_scope] : null,
      visa_sponsorship: has("visa") ? r[at.visa] : "unknown",
      classification_status: has("classification") ? r[at.classification] : "pending",
      company_slug: has("company_slug") ? r[at.company_slug] : null,
      repost_count_90d: has("reposts") ? r[at.reposts] || 0 : 0,
      page: has("page") ? r[at.page] || null : null,
      salary: null,
    };
    if (has("salary_min") && (r[at.salary_min] != null || r[at.salary_max] != null)) {
      j.salary = { min: r[at.salary_min], max: r[at.salary_max], currency: r[at.salary_currency],
        period: r[at.salary_period] };
    }
    j.country = j.countries[0] || null;
    j._title = j.title.toLowerCase();
    j._hay = (j.title + " " + j.company + " " + j.location).toLowerCase();
    return j;
  });
}

export function tokens(q) {
  return ((q || "").toLowerCase().match(/[\p{L}\p{N}_]+/gu) || []).slice(0, 12);
}

function value(j, group) {
  return group === "company" ? j.company_slug : j[group === "visa" ? "visa_sponsorship" : group];
}

function inGroup(j, group, selected) {
  if (group === "country") return j.countries.some((c) => selected.has(c));
  if (group === "city") return j.cities.some((c) => selected.has(c.toLowerCase()));
  return selected.has(value(j, group));
}

function salaryKey(j) {
  return j.salary ? (j.salary.max != null ? j.salary.max : j.salary.min) : null;
}

function salaryLow(j) {
  return j.salary ? (j.salary.min != null ? j.salary.min : j.salary.max) : null;
}

function baseFilter(state, now) {
  const words = tokens(state.q);
  let cutoff = null;
  if (state.posted_within) {
    cutoff = new Date(now.getTime() - state.posted_within * 86400000).toISOString().slice(0, 10);
  }
  return (j) => {
    if (state.status !== "all" && j.classification_status !== state.status) return false;
    for (const w of words) if (!j._hay.includes(w)) return false;
    if (cutoff && !(j.day >= cutoff)) return false;
    if (state.has_salary === true && !j.salary) return false;
    if (state.has_salary === false && j.salary) return false;
    if (state.hide_stalled && tierFor(j, now) === "evergreen_or_stalled") return false;
    if (state.salary_currency && (!j.salary || j.salary.currency !== state.salary_currency)) return false;
    if (state.salary_period && (!j.salary || j.salary.period !== state.salary_period)) return false;
    if (state.salary_min != null && !(salaryKey(j) >= state.salary_min)) return false; // range overlap
    if (state.salary_max != null && !(salaryLow(j) <= state.salary_max)) return false;
    return true;
  };
}

function comparator(state) {
  const sort = effectiveSort(state);
  const words = tokens(state.q);
  const byId = (a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  const undated = (a, b) => (!a.day) - (!b.day);
  const newest = (a, b) => undated(a, b) || (a.day < b.day ? 1 : a.day > b.day ? -1 : byId(a, b));
  if (sort === "relevance") {
    const inTitle = (j) => (words.every((w) => j._title.includes(w)) ? 0 : 1);
    return (a, b) => inTitle(a) - inTitle(b) || newest(a, b);
  }
  if (sort === "oldest") return (a, b) => undated(a, b) || (a.day < b.day ? -1 : a.day > b.day ? 1 : byId(a, b));
  if (sort === "company") {
    return (a, b) => a.company.localeCompare(b.company) || a.title.localeCompare(b.title) || byId(a, b);
  }
  if (sort === "salary_desc" || sort === "salary_asc") {
    const dir = sort === "salary_desc" ? -1 : 1;
    const key = sort === "salary_desc" ? salaryKey : (j) => (j.salary ? (j.salary.min != null ? j.salary.min : j.salary.max) : null);
    return (a, b) => {
      const x = key(a), y = key(b);
      if (x == null || y == null) return (x == null) - (y == null) || byId(a, b);
      return (x - y) * dir || byId(a, b);
    };
  }
  return newest;
}

function publicRow(j, labels) {
  return {
    id: j.id, title: j.title, company: j.company, company_slug: j.company_slug, location: j.location,
    country: j.country, countries: j.countries, cities: j.cities, remote_scope: j.remote_scope, work_mode: j.work_mode,
    category: j.category, category_label: labels.category[j.category] || null,
    subcategory: j.subcategory, subcategory_label: labels.subcategory[j.subcategory] || null,
    seniority: j.seniority, salary: j.salary, visa_sponsorship: j.visa_sponsorship, posted_at: j.posted_at,
    first_seen_at: j.first_seen_at, apply_url: j.apply_url, ats: j.ats, repost_count_90d: j.repost_count_90d,
    page: j.page || null,
    classification: { status: j.classification_status },
  };
}

export function createStaticSource(data, { now = () => new Date() } = {}) {
  const jobs = loadJobs(data);
  // Cities are grouped case-insensitively, shown with one spelling (the same choice as the API: MIN()).
  const spelling = new Map();
  jobs.forEach((j) => j.cities.forEach((c) => {
    const k = c.toLowerCase();
    if (!spelling.has(k) || c < spelling.get(k)) spelling.set(k, c);
  }));
  jobs.forEach((j) => { j.cities = [...new Set(j.cities.map((c) => spelling.get(c.toLowerCase())))]; });
  const tax = data.taxonomy || { version: null, categories: [], subcategories: [] };
  const labels = { category: {}, subcategory: {}, parent: {}, company: {} };
  tax.categories.forEach(([slug, label]) => { labels.category[slug] = label; });
  tax.subcategories.forEach(([slug, label, cat]) => { labels.subcategory[slug] = label; labels.parent[slug] = cat; });
  jobs.forEach((j) => { if (j.company_slug) labels.company[j.company_slug] = j.company; });

  function matchAll(state) {
    const base = baseFilter(state, now());
    const groups = MULTI.filter((g) => state.filters[g].length).map((g) =>
      [g, new Set(g === "city" ? state.filters[g].map((v) => v.toLowerCase()) : state.filters[g])]);
    const counts = {};
    MULTI.forEach((g) => { counts[g] = new Map(); });
    const bump = (g, j) => {
      const vals = g === "country" ? j.countries : g === "city" ? j.cities : [value(j, g)];
      for (const v of vals) if (v != null) counts[g].set(v, (counts[g].get(v) || 0) + 1);
    };
    const matches = [];
    for (const j of jobs) {
      if (!base(j)) continue;
      let failed = null, nFailed = 0;
      for (const [g, set] of groups) {
        if (!inGroup(j, g, set)) { failed = g; if (++nFailed > 1) break; }
      }
      if (nFailed === 0) { matches.push(j); MULTI.forEach((g) => bump(g, j)); }
      else if (nFailed === 1) bump(failed, j); // counts only toward the one group it fails
    }
    return { matches, counts };
  }

  function facets(state, counts) {
    const out = {};
    MULTI.forEach((g) => {
      const selected = state.filters[g];
      let items = [...counts[g].entries()].map(([v, n]) => ({ value: v, count: n }));
      items.sort((a, b) => b.count - a.count || (a.value < b.value ? -1 : a.value > b.value ? 1 : 0));
      items = items.slice(0, FACET_LIMIT[g] || DEFAULT_LIMIT);
      const fold = (v) => (g === "city" ? String(v).toLowerCase() : v);
      const chosen = new Set(selected.map(fold));
      const have = new Set(items.map((i) => fold(i.value)));
      selected.forEach((v) => { if (!have.has(fold(v))) { items.push({ value: v, count: 0 }); have.add(fold(v)); } });
      items.forEach((i) => {
        if (chosen.has(fold(i.value))) i.selected = true;
        if (g === "company") i.label = labels.company[i.value] || i.value;
        if (g === "category" && labels.category[i.value]) i.label = labels.category[i.value];
        if (g === "subcategory" && labels.subcategory[i.value]) {
          i.label = labels.subcategory[i.value];
          i.category = labels.parent[i.value];
        }
      });
      out[g] = items;
    });
    return out;
  }

  return {
    kind: "static",
    generatedAt: data.generated_at,
    counts: data.counts,
    taxonomy: tax,
    async search(state) {
      const { matches, counts } = matchAll(state);
      matches.sort(comparator(state));
      const pages = Math.ceil(matches.length / PAGE_SIZE);
      const page = Math.min(Math.max(1, state.page), Math.max(1, pages));
      const results = matches.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((j) => publicRow(j, labels));
      return {
        results,
        meta: { total: matches.length, page, page_size: PAGE_SIZE, pages, sort: effectiveSort(state),
          taxonomy_version: tax.version, withheld: 0, generated_at: data.generated_at, source: "static" },
        facets: facets(state, counts),
      };
    },
    async allMatches(state) {
      const { matches } = matchAll(state);
      return matches.sort(comparator(state)).map((j) => publicRow(j, labels));
    },
  };
}
