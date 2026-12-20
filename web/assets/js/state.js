// Filter state <-> URL. The URL is the source of truth: every view is a shareable link, Back/Forward work,
// and the same query string is sent unchanged to /api/jobs (see api/params.py for the server's rules).
// Pure functions only (no DOM), so they run under node:test.

export const MULTI = ["category", "subcategory", "seniority", "work_mode", "country", "city", "company", "ats", "visa"];
export const LEVELS = ["intern", "entry", "mid", "senior", "staff", "principal", "lead", "manager", "director",
  "executive", "unknown"];
export const WORK_MODES = ["remote", "hybrid", "onsite", "unknown"];
export const VISA = ["yes", "conditional", "no", "unknown"];
export const ATS = ["greenhouse", "lever", "ashby", "workday"];
export const STATUSES = ["classified", "uncategorized", "non_cs", "pending", "all"];
export const SORTS = ["relevance", "newest", "oldest", "company", "salary_desc", "salary_asc"];
export const PERIODS = ["year", "month", "week", "day", "hour"];
export const POSTED = [1, 3, 7, 14, 30];
export const PAGE_SIZE = 25;
const MAX_VALUES = 50;

const VALID = {
  category: (v) => /^[a-z0-9-]{1,60}$/.test(v),
  subcategory: (v) => /^[a-z0-9-]{1,60}$/.test(v),
  seniority: (v) => LEVELS.includes(v),
  work_mode: (v) => WORK_MODES.includes(v),
  country: (v) => /^[A-Z]{2}$/.test(v),
  city: (v) => /^[\p{L}][\p{L}\p{N} .'-]{0,59}$/u.test(v),
  company: (v) => /^[a-z0-9][a-z0-9_.-]{0,99}$/.test(v),
  ats: (v) => ATS.includes(v),
  visa: (v) => VISA.includes(v),
};
const NORMALIZE = { country: (v) => v.toUpperCase(), company: (v) => v.toLowerCase(),
  city: (v) => v.split(/\s+/).filter(Boolean).join(" ") };

export function emptyState() {
  const filters = {};
  MULTI.forEach((g) => { filters[g] = []; });
  return { q: "", filters, status: "classified", posted_within: null, has_salary: null, salary_currency: null,
    salary_period: null, salary_min: null, salary_max: null, hide_stalled: false, sort: null, page: 1 };
}

// Links shared before the CS rewrite used type/work/posted/state; translate them so old links keep working.
function legacy(p, s) {
  const type = p.get("type");
  if (type === "internship") s.filters.seniority.push("intern");
  if (type === "new_grad") s.filters.seniority.push("entry");
  const work = (p.get("work") || "").toLowerCase();
  if (work === "remote" || work === "hybrid") s.filters.work_mode.push(work);
  if (work === "on site") s.filters.work_mode.push("onsite");
  const st = p.get("state");
  if (st === "REMOTE") s.filters.work_mode.push("remote");
  else if (st && /^[A-Z]{2}$/.test(st)) s.filters.country.push("US");
  if (!p.has("posted_within") && /^\d+$/.test(p.get("posted") || "")) s.posted_within = Number(p.get("posted"));
}

// Spellings from the API brief (see api/params.py), accepted so those links open the same view.
const KEY_ALIASES = { visa_sponsorship: "visa", currency: "salary_currency" };
const VALUE_ALIASES = {
  seniority: { "new-grad": "entry", new_grad: "entry", newgrad: "entry", "entry-level": "entry", junior: "entry",
    internship: "intern" },
  work_mode: { "on-site": "onsite", on_site: "onsite" },
  salary_period: { annual: "year", annually: "year", yearly: "year", hourly: "hour", monthly: "month",
    weekly: "week", daily: "day" },
};

function aliases(raw) {
  const p = new URLSearchParams();
  for (const [k0, v0] of raw) {
    const k = KEY_ALIASES[k0] || k0;
    const map = VALUE_ALIASES[k];
    const v = map ? v0.split(",").map((x) => map[x.trim().toLowerCase()] || x.trim()).join(",") : v0;
    if (k === "remote") {
      if (v === "true" || v === "1") p.append("work_mode", "remote");
      if (v === "false" || v === "0") p.append("work_mode", "hybrid,onsite");
    } else if (k === "posted_within") {
      const m = /^(\d{1,4})([dh]?)$/.exec(v.toLowerCase());
      if (m) p.set(k, String(m[2] === "h" ? Math.max(1, Math.ceil(Number(m[1]) / 24)) : Number(m[1])));
    } else {
      p.append(k, v);
    }
  }
  return p;
}

export function parseState(search) {
  const p = aliases(new URLSearchParams(search || ""));
  const s = emptyState();
  legacy(p, s);
  MULTI.forEach((g) => {
    p.getAll(g).forEach((raw) => raw.split(",").forEach((v) => {
      v = v.trim();
      if (NORMALIZE[g]) v = NORMALIZE[g](v);
      if (v && VALID[g](v) && !s.filters[g].includes(v) && s.filters[g].length < MAX_VALUES) s.filters[g].push(v);
    }));
  });
  s.q = (p.get("q") || "").slice(0, 200);
  if (STATUSES.includes(p.get("status"))) s.status = p.get("status");
  const days = Number(p.get("posted_within"));
  if (Number.isInteger(days) && days >= 1 && days <= 365) s.posted_within = days;
  else if (!(s.posted_within >= 1 && s.posted_within <= 365)) s.posted_within = null;
  const hs = p.get("has_salary");
  if (hs === "true" || hs === "1") s.has_salary = true;
  if (hs === "false" || hs === "0") s.has_salary = false;
  const hst = p.get("hide_stalled");
  if (hst === "true" || hst === "1") s.hide_stalled = true;
  const cur = (p.get("salary_currency") || "").toUpperCase();
  if (/^[A-Z]{3}$/.test(cur)) s.salary_currency = cur;
  if (PERIODS.includes(p.get("salary_period"))) s.salary_period = p.get("salary_period");
  for (const name of ["salary_min", "salary_max"]) {
    const v = Number(p.get(name));
    if (p.get(name) && Number.isFinite(v) && v >= 0 && s.salary_currency && s.salary_period) s[name] = v;
  }
  if (SORTS.includes(p.get("sort"))) s.sort = p.get("sort");
  const page = Number(p.get("page"));
  if (Number.isInteger(page) && page >= 1 && page <= 100000) s.page = page;
  return clean(s);
}

// Drop combinations the server would reject, so a hand-edited link degrades instead of failing.
export function clean(s) {
  if (s.sort === "relevance" && !s.q.trim()) s.sort = null;
  if (s.sort && s.sort.startsWith("salary_") && !(s.salary_currency && s.salary_period)) s.sort = null;
  if (!(s.salary_currency && s.salary_period)) { s.salary_min = null; s.salary_max = null; }
  if (s.salary_min != null && s.salary_max != null && s.salary_min > s.salary_max) s.salary_max = null;
  return s;
}

export function effectiveSort(s) {
  return s.sort || (s.q.trim() ? "relevance" : "newest");
}

export function toQuery(s) {
  const p = new URLSearchParams();
  if (s.q.trim()) p.set("q", s.q.trim());
  MULTI.forEach((g) => s.filters[g].forEach((v) => p.append(g, v)));
  if (s.status !== "classified") p.set("status", s.status);
  if (s.posted_within) p.set("posted_within", String(s.posted_within));
  if (s.has_salary != null) p.set("has_salary", String(s.has_salary));
  if (s.hide_stalled) p.set("hide_stalled", "true");
  if (s.salary_currency) p.set("salary_currency", s.salary_currency);
  if (s.salary_period) p.set("salary_period", s.salary_period);
  if (s.salary_min != null) p.set("salary_min", String(s.salary_min));
  if (s.salary_max != null) p.set("salary_max", String(s.salary_max));
  if (s.sort && s.sort !== (s.q.trim() ? "relevance" : "newest")) p.set("sort", s.sort);
  if (s.page > 1) p.set("page", String(s.page));
  return p.toString();
}

function copy(s) {
  const filters = {};
  MULTI.forEach((g) => { filters[g] = s.filters[g].slice(); });
  return { ...s, filters };
}

// Every change except paging returns to page 1.
export function update(s, changes) {
  const next = copy(s);
  Object.assign(next, changes);
  if (!("page" in changes)) next.page = 1;
  return clean(next);
}

export function toggle(s, group, value) {
  const next = copy(s);
  const list = next.filters[group];
  const i = list.indexOf(value);
  if (i >= 0) list.splice(i, 1); else if (VALID[group](value)) list.push(value);
  if (group === "category" && i >= 0) {
    // unselecting a category drops its now-hidden specialties only when no category is left
    if (!list.length) next.filters.subcategory = [];
  }
  next.page = 1;
  return clean(next);
}

export function activeCount(s) {
  let n = MULTI.reduce((a, g) => a + s.filters[g].length, 0);
  if (s.posted_within) n++;
  if (s.has_salary != null) n++;
  if (s.hide_stalled) n++;
  if (s.salary_currency || s.salary_period || s.salary_min != null || s.salary_max != null) n++;
  if (s.status !== "classified") n++;
  return n;
}
