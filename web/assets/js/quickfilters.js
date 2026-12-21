// The filters inside #board-form: one <select> per facet, so the form is a complete declarative WebMCP tool
// (an agent fills named fields and submits) and a one-row filter bar for people. They read and write the same
// URL state as the sidebar. A select shows one value; when the sidebar holds several, it says "Several" and
// leaves them alone until a value is picked. Pure functions (no DOM), so they run under node:test.

import { LEVELS, POSTED, VISA, WORK_MODES, update } from "./state.js";

export const SEVERAL = "several";
export const GROUPS = ["category", "seniority", "work_mode", "visa"];
export const VALUES = { seniority: LEVELS, work_mode: WORK_MODES, visa: VISA };

// state -> the value each form field shows
export function fieldsFromState(state) {
  const out = {};
  for (const g of GROUPS) {
    const list = state.filters[g];
    out[g] = list.length === 0 ? "" : list.length === 1 ? list[0] : SEVERAL;
  }
  out.posted_within = state.posted_within ? String(state.posted_within) : "";
  out.hide_stalled = state.hide_stalled === true;
  return out;
}

// form field values -> the next state. Invalid values are ignored, "several" keeps the sidebar's selection.
export function stateFromFields(state, fields) {
  let next = state;
  for (const g of GROUPS) {
    if (!(g in fields)) continue;
    const v = String(fields[g] ?? "").trim();
    if (v === SEVERAL) continue;
    if (v && g in VALUES && !VALUES[g].includes(v)) continue;
    if (v && g === "category" && !/^[a-z0-9-]{1,60}$/.test(v)) continue;
    const list = v ? [v] : [];
    if (list.join() === state.filters[g].join()) continue;
    const filters = { ...next.filters, [g]: list };
    if (g === "category") filters.subcategory = [];  // specialties belong to the categories they came from
    next = update(next, { filters });
  }
  if ("posted_within" in fields) {
    const days = Number(fields.posted_within);
    const posted_within = POSTED.includes(days) ? days : fields.posted_within ? state.posted_within : null;
    if (posted_within !== next.posted_within) next = update(next, { posted_within });
  }
  if ("hide_stalled" in fields) {
    const hide = fields.hide_stalled === true || fields.hide_stalled === "on" || fields.hide_stalled === "true";
    if (hide !== next.hide_stalled) next = update(next, { hide_stalled: hide });
  }
  return next;
}
