// DOM rendering. Every node is built with createElement/textContent: job data is never parsed as HTML.
// Apply links are rendered only for https URLs.

import { PERIODS, POSTED } from "./state.js";
import { STALE_TIP, TIER_LABELS, tierFor } from "./tier.js";
import { logoTile } from "./logos.js";

export { STALE_TIP, TIER_LABELS, tierFor };

export const GROUP_LABELS = {
  category: "Category", subcategory: "Specialty", seniority: "Seniority", work_mode: "Work mode",
  country: "Country", city: "City", company: "Company", ats: "Job board", visa: "Visa sponsorship",
};
export const VALUE_LABELS = {
  seniority: { intern: "Intern", entry: "Entry level", mid: "Mid level", senior: "Senior", staff: "Staff",
    principal: "Principal", lead: "Lead", manager: "Manager", director: "Director", executive: "Executive",
    unknown: "Not stated" },
  work_mode: { remote: "Remote", hybrid: "Hybrid", onsite: "On site", unknown: "Not stated" },
  visa: { yes: "Sponsors visas", conditional: "Case by case", no: "No sponsorship", unknown: "Not stated" },
  ats: { greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", workday: "Workday" },
};
export const STATUS_LABELS = { classified: "CS roles", uncategorized: "Needs review", non_cs: "Non-CS roles",
  pending: "Not yet classified", all: "All jobs" };
const PERIOD_SHORT = { year: "yr", month: "mo", week: "wk", day: "day", hour: "hr" };
const CURRENCIES = ["USD", "CAD", "GBP", "EUR", "INR", "AUD", "SGD", "JPY", "CHF", "PLN", "BRL", "MXN", "ILS"];
const COLLAPSED = 8;

const TIER_KIND = { fresh: "green", active: "", extended: "amber", evergreen_or_stalled: "" };

let regionNames = null;
try { regionNames = new Intl.DisplayNames(["en"], { type: "region" }); } catch { /* older browsers */ }

export function countryName(code) {
  try { return (regionNames && regionNames.of(code)) || code; } catch { return code; }
}

export function el(doc, tag, attrs, ...children) {
  const node = doc.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k === "dataset") Object.assign(node.dataset, v);
      else if (k in node && typeof v !== "string") node[k] = v;
      else node.setAttribute(k, v === true ? "" : String(v));
    }
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(typeof c === "string" ? doc.createTextNode(c) : c);
  }
  return node;
}

export function safeUrl(url) {
  if (typeof url !== "string") return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" && !u.username && !u.password ? u.href : null;
  } catch {
    return null;
  }
}

export function fmt(n) { return Number(n).toLocaleString("en-US"); }

export function label(group, item) {
  if (item.label) return item.label;
  if (VALUE_LABELS[group] && VALUE_LABELS[group][item.value]) return VALUE_LABELS[group][item.value];
  if (group === "country") return countryName(item.value);
  return item.value;
}

export function salaryText(s) {
  if (!s || (s.min == null && s.max == null)) return "";
  let f;
  try {
    f = new Intl.NumberFormat("en-US", { style: "currency", currency: s.currency || "USD", notation: "compact",
      minimumFractionDigits: 0, maximumFractionDigits: 1 });
  } catch {
    f = { format: (n) => `${fmt(n)} ${s.currency || ""}`.trim() };
  }
  const range = s.min != null && s.max != null && s.min !== s.max ? `${f.format(s.min)}–${f.format(s.max)}`
    : f.format(s.min != null ? s.min : s.max);
  const per = PERIOD_SHORT[s.period] ? ` / ${PERIOD_SHORT[s.period]}` : "";
  const code = s.currency && s.currency !== "USD" ? ` ${s.currency}` : "";
  return range + code + per;
}

// The employer's posting date only; when a board gives none, no date is shown (never our ingestion time).
export function postedLabel(job, now = new Date()) {
  const d = job.posted_at;
  if (!d) return "";
  const day = new Date(d.slice(0, 10) + "T00:00:00Z");
  const today = new Date(now.toISOString().slice(0, 10) + "T00:00:00Z");
  const days = Math.round((today - day) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 30) return `${days}d ago`;
  return day.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

function pill(doc, text, kind) {
  return el(doc, "span", { class: kind ? `pill pill-${kind}` : "pill", text });
}

// A role's own page on this site: a root-relative /jobs/... path, nothing else.
export function pagePath(page) {
  return typeof page === "string" && /^\/jobs\/[a-z0-9-]+\/[a-z0-9-]+\/$/.test(page) ? page : null;
}

export function jobRow(doc, job, now) {
  const url = safeUrl(job.apply_url);
  const page = pagePath(job.page);
  const titleNode = page
    ? el(doc, "a", { href: page, text: job.title })
    : url
      ? el(doc, "a", { href: url, target: "_blank", rel: "noopener noreferrer", text: job.title })
      : el(doc, "span", { text: job.title });
  const sub = el(doc, "div", { class: "job-sub" }, job.company || "");
  if (job.location) sub.append(el(doc, "span", { class: "sep", text: "/" }), job.location.replace(/; /g, " · "));
  const tags = [];
  if (job.subcategory_label || job.category_label) tags.push(pill(doc, job.subcategory_label || job.category_label, "blue"));
  if (job.seniority && job.seniority !== "unknown") tags.push(pill(doc, VALUE_LABELS.seniority[job.seniority] || job.seniority));
  if (job.work_mode && job.work_mode !== "unknown") tags.push(pill(doc, VALUE_LABELS.work_mode[job.work_mode] || job.work_mode));
  const pay = salaryText(job.salary);
  if (pay) tags.push(pill(doc, pay, "green"));
  if (job.visa_sponsorship === "yes") tags.push(pill(doc, "Sponsors visas", "green"));
  if (job.visa_sponsorship === "conditional") tags.push(pill(doc, "Visa: case by case", "amber"));
  if (job.visa_sponsorship === "no") tags.push(pill(doc, "No visa sponsorship"));
  const status = job.classification && job.classification.status;
  if (status === "uncategorized") tags.push(pill(doc, "Needs review", "amber"));
  const tier = tierFor(job, now);
  if (tier) {
    const badge = pill(doc, TIER_LABELS[tier], TIER_KIND[tier]);
    badge.classList.add("pill-tier");
    badge.dataset.tier = tier;
    const reposts = Number(job.repost_count_90d) || 0;
    badge.title = reposts ? `${STALE_TIP}. Reposted ${reposts}× in 90 days.` : STALE_TIP;
    tags.push(badge);
  }
  return el(doc, "li", { class: "job" },
    el(doc, "div", { class: "job-logo" }, logoTile(doc, job.company, job.company_slug)),
    el(doc, "div", { class: "job-main" }, el(doc, "div", { class: "job-title" }, titleNode), sub),
    el(doc, "div", { class: "job-side" },
      url ? el(doc, "a", { class: "btn apply", href: url, target: "_blank", rel: "noopener noreferrer",
        text: "Apply", "aria-label": `Apply: ${job.title} at ${job.company}` }) : null,
      el(doc, "span", { class: "job-date", text: postedLabel(job, now) })),
    el(doc, "div", { class: "job-tags" }, tags));
}

export function renderResults(doc, list, results, now) {
  if (!results.length) {
    list.replaceChildren(el(doc, "li", { class: "empty", text: "No jobs match these filters. Try removing one." }));
    return;
  }
  list.replaceChildren(...results.map((j) => jobRow(doc, j, now)));
}

export function renderMessage(doc, list, text, onRetry) {
  const li = el(doc, "li", { class: "empty" }, el(doc, "span", { text }));
  if (onRetry) {
    const b = el(doc, "button", { class: "btn retry", type: "button", text: "Retry" });
    b.addEventListener("click", onRetry);
    li.append(" ", b);
  }
  list.replaceChildren(li);
}

// ----- sidebar -----

function facetGroup(doc, group, { search } = {}) {
  return el(doc, "details", { class: "facet", open: true, dataset: { group } },
    el(doc, "summary", null, el(doc, "span", { text: GROUP_LABELS[group] }),
      el(doc, "span", { class: "facet-selected mono" })),
    search ? el(doc, "input", { class: "facet-search", type: "search", placeholder: search, autocomplete: "off",
      "aria-label": `Search ${GROUP_LABELS[group].toLowerCase()}`, dataset: { filterFor: group } }) : null,
    el(doc, "p", { class: "facet-hint", hidden: true }),
    el(doc, "ul", { class: "facet-list" }),
    el(doc, "button", { class: "facet-more btn-link", type: "button", hidden: true, dataset: { moreFor: group } }));
}

export function buildSidebar(doc, root) {
  const posted = el(doc, "details", { class: "facet", open: true, dataset: { group: "posted_within" } },
    el(doc, "summary", null, el(doc, "span", { text: "Posted" }), el(doc, "span", { class: "facet-selected mono" })),
    el(doc, "ul", { class: "facet-list" },
      [["", "Any time"], ...POSTED.map((d) => [String(d), d === 1 ? "Past 24 hours" : `Past ${d} days`])].map(([v, t]) =>
        el(doc, "li", null, el(doc, "label", { class: "facet-option" },
          el(doc, "input", { type: "radio", name: "posted_within", value: v }), el(doc, "span", { text: t }))))),
    el(doc, "label", { class: "facet-option", title: STALE_TIP },
      el(doc, "input", { type: "checkbox", id: "hide_stalled" }),
      el(doc, "span", { text: "Hide evergreen / recycled (open 60+ days or reposted 3+ times)" })));
  const salary = el(doc, "details", { class: "facet", open: true, dataset: { group: "salary" } },
    el(doc, "summary", null, el(doc, "span", { text: "Salary" }), el(doc, "span", { class: "facet-selected mono" })),
    el(doc, "label", { class: "facet-option" }, el(doc, "input", { type: "checkbox", id: "has_salary" }),
      el(doc, "span", { text: "Only jobs that list pay" })),
    el(doc, "div", { class: "salary-row" },
      el(doc, "select", { id: "salary_currency", class: "select", "aria-label": "Currency" },
        el(doc, "option", { value: "", text: "Currency" }), CURRENCIES.map((c) => el(doc, "option", { value: c, text: c }))),
      el(doc, "select", { id: "salary_period", class: "select", "aria-label": "Pay period" },
        el(doc, "option", { value: "", text: "Period" }), PERIODS.map((p) => el(doc, "option", { value: p, text: `per ${p}` })))),
    el(doc, "div", { class: "salary-row" },
      el(doc, "input", { id: "salary_min", class: "search", type: "number", min: "0", step: "1000", inputmode: "numeric",
        placeholder: "Min", "aria-label": "Minimum salary" }),
      el(doc, "input", { id: "salary_max", class: "search", type: "number", min: "0", step: "1000", inputmode: "numeric",
        placeholder: "Max", "aria-label": "Maximum salary" })),
    el(doc, "p", { class: "facet-hint", text: "Pick a currency and period to set a range. A job matches when its "
      + "pay range overlaps yours. Amounts are never converted between currencies." }));
  root.replaceChildren(
    facetGroup(doc, "category"),
    facetGroup(doc, "subcategory", { search: "Filter specialties" }),
    facetGroup(doc, "seniority"),
    facetGroup(doc, "work_mode"),
    posted,
    facetGroup(doc, "country", { search: "Filter countries" }),
    facetGroup(doc, "city", { search: "Filter cities" }),
    salary,
    facetGroup(doc, "visa"),
    facetGroup(doc, "company", { search: "Filter companies" }),
    facetGroup(doc, "ats"));
}

export function renderFacet(doc, groupEl, group, items, { filterText = "", expanded = false, state }) {
  const list = groupEl.querySelector(".facet-list");
  const hint = groupEl.querySelector(".facet-hint");
  const more = groupEl.querySelector(".facet-more");
  let shown = items;
  hint.hidden = true;
  if (group === "subcategory" && !state.filters.category.length && !state.filters.subcategory.length) {
    hint.textContent = "Choose a category to see its specialties.";
    hint.hidden = false;
    shown = [];
  } else if (group === "subcategory" && state.filters.category.length) {
    shown = items.filter((i) => i.selected || !i.category || state.filters.category.includes(i.category));
  }
  const f = filterText.trim().toLowerCase();
  if (f) shown = shown.filter((i) => label(group, i).toLowerCase().includes(f) || String(i.value).toLowerCase().includes(f));
  const total = shown.length;
  if (!expanded && !f && total > COLLAPSED) {
    const sel = shown.filter((i) => i.selected);
    shown = shown.slice(0, COLLAPSED).concat(sel.filter((i) => shown.indexOf(i) >= COLLAPSED));
  }
  list.replaceChildren(...shown.map((i) => el(doc, "li", null,
    el(doc, "label", { class: i.count || i.selected ? "facet-option" : "facet-option is-empty" },
      el(doc, "input", { type: "checkbox", value: String(i.value), checked: !!i.selected,
        disabled: !i.count && !i.selected, dataset: { group } }),
      el(doc, "span", { class: "facet-label", text: label(group, i) }),
      el(doc, "span", { class: "facet-count mono", text: fmt(i.count) })))));
  if (!shown.length && hint.hidden) {
    hint.textContent = f ? "No matches." : "Nothing to filter here.";
    hint.hidden = false;
  }
  more.hidden = f !== "" || total <= COLLAPSED;
  more.textContent = expanded ? "Show fewer" : `Show all ${fmt(total)}`;
  const n = state.filters[group].length;
  groupEl.querySelector(".facet-selected").textContent = n ? String(n) : "";
}

export function chipsFor(state, facets) {
  const chips = [];
  const find = (g, v) => (facets && facets[g] || []).find((i) => i.value === v) || { value: v };
  if (state.q.trim()) chips.push({ kind: "q", text: `“${state.q.trim()}”` });
  for (const g of Object.keys(state.filters)) {
    for (const v of state.filters[g]) chips.push({ kind: "filter", group: g, value: v, text: label(g, find(g, v)) });
  }
  if (state.posted_within) chips.push({ kind: "posted_within", text: state.posted_within === 1 ? "Past 24 hours" : `Past ${state.posted_within} days` });
  if (state.has_salary === true) chips.push({ kind: "has_salary", text: "Lists pay" });
  if (state.has_salary === false) chips.push({ kind: "has_salary", text: "No pay listed" });
  if (state.hide_stalled) chips.push({ kind: "hide_stalled", text: "Hiding evergreen / recycled" });
  if (state.salary_currency || state.salary_period || state.salary_min != null || state.salary_max != null) {
    const range = state.salary_min != null && state.salary_max != null ? `${fmt(state.salary_min)}–${fmt(state.salary_max)}`
      : state.salary_min != null ? `≥ ${fmt(state.salary_min)}` : state.salary_max != null ? `≤ ${fmt(state.salary_max)}` : "";
    const parts = [range, state.salary_currency || "", state.salary_period ? `/ ${state.salary_period}` : ""].filter(Boolean);
    chips.push({ kind: "salary", text: `Pay ${parts.join(" ")}` });
  }
  if (state.status !== "classified") chips.push({ kind: "status", text: STATUS_LABELS[state.status] });
  return chips;
}

export function renderChips(doc, root, chips) {
  root.replaceChildren(...chips.map((c) => el(doc, "button", { class: "chip", type: "button",
    "aria-label": `Remove filter ${c.text}`, dataset: { kind: c.kind, group: c.group || "", value: c.value || "" } },
  el(doc, "span", { text: c.text }), el(doc, "span", { class: "chip-x", "aria-hidden": "true", text: "×" }))));
  root.hidden = !chips.length;
}
