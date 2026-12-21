// "I'm looking for <role type> at <level>": one plain-language filter on top of the sidebar facets.
// It writes the same category/seniority filters the sidebar does, so the URL stays the single source of truth,
// and it remembers the choice on this device so a returning job hunter lands on their own roles.
// Pure functions except load/save (localStorage), so they run under node:test.

import { update } from "./state.js";

const KEY = "jobsboard-finder";

// Most postings for mid-level roles state no level at all ("Software Engineer"), so "Mid level" includes them.
export const LEVEL_GROUPS = [
  { id: "intern", label: "Internship", values: ["intern"] },
  { id: "entry", label: "New grad / entry level", values: ["entry"] },
  { id: "mid", label: "Mid level (or level not stated)", values: ["mid", "unknown"] },
  { id: "senior", label: "Senior", values: ["senior"] },
  { id: "staff", label: "Staff, principal or lead", values: ["lead", "principal", "staff"] },
  { id: "manager", label: "Manager, director or above", values: ["director", "executive", "manager"] },
];

const same = (a, b) => a.length === b.length && [...a].sort().every((v, i) => v === [...b].sort()[i]);

// Which finder choices describe the current state. "custom" means the sidebar holds a combination the finder
// cannot show; the finder then says so instead of pretending.
export function finderFromState(state) {
  const cats = state.filters.category;
  const role = cats.length === 0 ? "" : cats.length === 1 ? cats[0] : "custom";
  const levels = state.filters.seniority;
  const group = LEVEL_GROUPS.find((g) => same(g.values, levels));
  const level = levels.length === 0 ? "" : group ? group.id : "custom";
  return { role, level };
}

export function applyFinder(state, { role, level }) {
  const filters = Object.fromEntries(Object.entries(state.filters).map(([k, v]) => [k, v.slice()]));
  if (role !== "custom") {
    filters.category = role ? [role] : [];
    if (filters.category.join() !== state.filters.category.join()) filters.subcategory = [];
  }
  if (level !== "custom") {
    const group = LEVEL_GROUPS.find((g) => g.id === level);
    filters.seniority = group ? group.values.slice() : [];
  }
  return update(state, { filters });
}

export function loadFinder(storage) {
  try {
    const v = JSON.parse(storage.getItem(KEY) || "null");
    if (!v || typeof v !== "object") return null;
    const role = typeof v.role === "string" && /^[a-z0-9-]{0,60}$/.test(v.role) ? v.role : "";
    const level = LEVEL_GROUPS.some((g) => g.id === v.level) ? v.level : "";
    return role || level ? { role, level } : null;
  } catch { return null; }
}

export function saveFinder(storage, { role, level }) {
  try {
    if (role === "custom" || level === "custom") return;
    if (role || level) storage.setItem(KEY, JSON.stringify({ role, level }));
    else storage.removeItem(KEY);
  } catch { /* private mode: the choice still applies to this visit through the URL */ }
}
