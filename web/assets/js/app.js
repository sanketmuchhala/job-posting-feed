// Board controller: URL state -> source.search() -> render. The URL is the only state that persists.
// Filter clicks push a history entry (Back undoes them); typing in search replaces it (debounced).
// Requests carry a sequence number and an AbortController, so a slow, older response never overwrites
// a newer one.

import { MULTI, POSTED, SORTS, activeCount, effectiveSort, parseState, toQuery, toggle, update } from "./state.js";
import { loadKnownLogos } from "./logos.js";
import { LEVEL_GROUPS, applyFinder, finderFromState, loadFinder, saveFinder } from "./finder.js";
import { GROUPS as QUICK, SEVERAL, VALUES as QUICK_VALUES, fieldsFromState, stateFromFields } from "./quickfilters.js";
import { STATUS_LABELS, VALUE_LABELS, buildSidebar, chipsFor, el, fmt, renderChips, renderFacet, renderMessage,
  renderResults } from "./render.js";

const SEARCH_DELAY = 250;

export function start({ doc = document, win = window, source, now = () => new Date() }) {
  const $ = (id) => doc.getElementById(id);
  let state = parseState(win.location.search);
  let storage = null;
  try { storage = win.localStorage; } catch { /* storage blocked: the finder still works for this visit */ }
  const saved = storage && loadFinder(storage);
  // A shared link wins; a bare visit opens the job hunter's own roles.
  if (saved && !win.location.search) state = applyFinder(state, saved);
  let seq = 0, controller = null, lastBody = null, timer = null, idle = Promise.resolve();
  const expanded = new Set();
  const filterText = {};

  buildSidebar(doc, $("facets"));
  // Quick filters inside #board-form (declarative WebMCP): fixed values now, category labels with the facets.
  for (const g of Object.keys(QUICK_VALUES)) {
    $(`qf-${g}`).append(...QUICK_VALUES[g].map((v) => el(doc, "option", { value: v,
      text: (VALUE_LABELS[g] && VALUE_LABELS[g][v]) || v })));
  }
  $("qf-posted_within").append(...POSTED.map((d) => el(doc, "option", { value: String(d),
    text: d === 1 ? "Past 24 hours" : `Past ${d} days` })));
  function setQuickSelect(select, value) {
    let several = select.querySelector(`option[value="${SEVERAL}"]`);
    if (value === SEVERAL && !several) {
      several = el(doc, "option", { value: SEVERAL, text: "Several (see filters)" });
      select.append(several);
    }
    if (value !== SEVERAL && several) several.remove();
    if (value && !select.querySelector(`option[value="${value}"]`)) {
      select.append(el(doc, "option", { value, text: value }));  // label arrives with the next facet counts
    }
    select.value = value;
  }
  function syncQuick() {
    const f = fieldsFromState(state);
    for (const g of QUICK) setQuickSelect($(`qf-${g}`), f[g]);
    $("qf-posted_within").value = f.posted_within;
    $("qf-hide_stalled").checked = f.hide_stalled;
  }
  function quickFields() {
    const out = {};
    for (const g of QUICK) out[g] = $(`qf-${g}`).value;
    out.posted_within = $("qf-posted_within").value;
    out.hide_stalled = $("qf-hide_stalled").checked;
    return out;
  }
  $("pref-level").append(...LEVEL_GROUPS.map((g) => el(doc, "option", { value: g.id, text: g.label })));
  const CUSTOM = "custom";
  function setFinderSelect(select, value) {
    let custom = select.querySelector(`option[value="${CUSTOM}"]`);
    if (value === CUSTOM && !custom) {
      custom = el(doc, "option", { value: CUSTOM, text: "Several (see filters)" });
      select.append(custom);
    }
    if (value !== CUSTOM && custom) custom.remove();
    if (value && !select.querySelector(`option[value="${value}"]`)) {
      select.append(el(doc, "option", { value, text: value }));  // label arrives with the next facet counts
    }
    select.value = value;
  }
  function renderFinderRoles(items) {
    const select = $("pref-role");
    const current = finderFromState(state).role;
    const options = items.filter((i) => i.count || i.value === current)
      .map((i) => el(doc, "option", { value: i.value, text: `${i.label || i.value} (${fmt(i.count)})` }));
    select.replaceChildren(el(doc, "option", { value: "", text: "Any type of role" }), ...options);
    setFinderSelect(select, current);
    const quick = $("qf-category");
    quick.replaceChildren(el(doc, "option", { value: "", text: "Any category" }),
      ...options.map((o) => o.cloneNode(true)));
    setQuickSelect(quick, fieldsFromState(state).category);
  }
  function syncFinder() {
    const f = finderFromState(state);
    setFinderSelect($("pref-role"), f.role);
    setFinderSelect($("pref-level"), f.level);
    $("finder-note").textContent = f.role || f.level
      ? "Showing only these roles. Saved on this device; pick \u201cAny\u201d to see everything."
      : "Pick a role type and level and the board shows only those. We remember it on this device.";
  }
  function onFinderChange() {
    const choice = { role: $("pref-role").value, level: $("pref-level").value };
    if (storage) saveFinder(storage, choice);
    commit(applyFinder(state, choice));
  }
  $("pref-role").addEventListener("change", onFinderChange);
  $("pref-level").addEventListener("change", onFinderChange);
  $("status").replaceChildren(...Object.entries(STATUS_LABELS).map(([v, t]) => el(doc, "option", { value: v, text: t })));
  if (source.kind === "static") {
    $("source-note").textContent = "Filtering in your browser from the latest export. Search covers titles, "
      + "companies and locations.";
    $("source-note").hidden = false;
  }
  $("export").hidden = typeof source.allMatches !== "function";

  function writeUrl(push) {
    const qs = toQuery(state);
    const url = (qs ? "?" + qs : win.location.pathname) + win.location.hash;
    if (push) win.history.pushState(null, "", url); else win.history.replaceState(null, "", url);
  }

  function syncControls() {
    if (doc.activeElement !== $("q")) $("q").value = state.q;
    const sort = effectiveSort(state);
    const relevance = $("sort").querySelector('option[value="relevance"]');
    relevance.disabled = !state.q.trim();
    const salaryOk = !!(state.salary_currency && state.salary_period);
    $("sort").querySelectorAll('option[value^="salary_"]').forEach((o) => { o.disabled = !salaryOk; });
    $("sort").value = sort;
    $("status").value = state.status;
    doc.querySelectorAll('input[name="posted_within"]').forEach((r) => {
      r.checked = r.value === String(state.posted_within || "");
    });
    $("has_salary").checked = state.has_salary === true;
    $("hide_stalled").checked = state.hide_stalled === true;
    $("salary_currency").value = state.salary_currency || "";
    $("salary_period").value = state.salary_period || "";
    for (const id of ["salary_min", "salary_max"]) {
      if (doc.activeElement !== $(id)) $(id).value = state[id] != null ? state[id] : "";
      $(id).disabled = !salaryOk;
    }
    const n = activeCount(state);
    $("filter-count").textContent = n ? String(n) : "";
    $("clear-all").hidden = !(n || state.q.trim());
    syncFinder();
    syncQuick();
  }

  function renderFacets() {
    if (!lastBody || !lastBody.facets) return;
    doc.querySelectorAll("#facets details[data-group]").forEach((g) => {
      const group = g.dataset.group;
      if (!MULTI.includes(group)) return;
      renderFacet(doc, g, group, lastBody.facets[group] || [], { filterText: filterText[group] || "",
        expanded: expanded.has(group), state });
    });
    const sal = [state.has_salary === true ? "pay" : "", state.salary_currency || "",
      state.salary_min != null || state.salary_max != null ? "range" : ""].filter(Boolean).length;
    doc.querySelector('details[data-group="salary"] .facet-selected').textContent = sal ? String(sal) : "";
    doc.querySelector('details[data-group="posted_within"] .facet-selected').textContent =
      (state.posted_within ? 1 : 0) + (state.hide_stalled ? 1 : 0) || "";
  }

  function sourceNote() {
    const note = $("source-note");
    const unhealthy = ["failed", "degraded"].includes(source.statusInfo?.health);
    note.hidden = source.kind !== "static" && !source.statusInfo?.stale && !unhealthy;
    if (source.kind === "static") note.textContent = source.fallbackReason ||
      "Saved repository snapshot. These results may be stale; live API is not configured.";
    else if (unhealthy) note.textContent = "Live API connected; the latest collection had source failures. Previously collected jobs remain available.";
    else if (source.statusInfo?.stale) note.textContent = "Live API connected, but its last collection is stale or unknown.";
    $("export").hidden = typeof source.allMatches !== "function";
  }

  function renderBody(body) {
    sourceNote();
    lastBody = body;
    const m = body.meta;
    renderResults(doc, $("jobs"), body.results, now());
    renderFacets();
    if (body.facets && body.facets.category) renderFinderRoles(body.facets.category);
    renderChips(doc, $("chips"), chipsFor(state, body.facets));
    $("result-count").textContent = `${fmt(m.total)} ${m.total === 1 ? "job" : "jobs"}`;
    const pages = Math.max(1, m.pages);
    if (state.page > pages) { state = update(state, { page: pages }); writeUrl(false); }
    $("pager").hidden = pages <= 1;
    $("page").max = String(pages);
    $("page").value = String(m.page);
    $("page").style.setProperty("--fill", `${pages > 1 ? ((m.page - 1) / (pages - 1)) * 100 : 0}%`);
    $("page-label").textContent = `Page ${fmt(m.page)} of ${fmt(pages)}`;
    $("prev").disabled = m.page <= 1;
    $("next").disabled = m.page >= pages;
    const updatedAt = source.kind === "static" ? (source.generatedAt || m.generated_at) : source.statusInfo?.data_updated_at;
    if (updatedAt) {
      $("updated").textContent = (source.kind === "static" ? "Snapshot " : "Data updated ") + new Date(updatedAt).toLocaleString(undefined,
        { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    }
    if (!updatedAt) $("updated").textContent = source.kind === "server" ? "Live API · collection time unavailable" : "Snapshot date unavailable";
    if (source.kind === "server") $("summary").textContent = `${fmt(m.total)} matching jobs · Live API`;
    if (source.counts && source.kind === "static") $("summary").textContent = `${fmt(source.counts.open)} open jobs · ${fmt(source.counts.companies)} companies`;
  }

  function run({ background = false } = {}) {
    const my = ++seq;
    if (controller) controller.abort();
    controller = typeof AbortController === "function" ? new AbortController() : null;
    $("jobs").setAttribute("aria-busy", "true");
    idle = Promise.resolve().then(() => source.search(state, controller && controller.signal)).then((body) => {
      if (my !== seq) return;
      const pages = Math.max(1, body.meta.pages);
      if (state.page > pages) {
        state = update(state, { page: pages }); writeUrl(false); syncControls();
        return run({ background });
      }
      renderBody(body);
    }, (err) => {
      if (my !== seq || (err && err.name === "AbortError")) return;
      const detail = err && err.details && err.details.length ? ` (${err.details.join("; ")})` : "";
      if (lastBody && background) {
        $("source-note").hidden = false;
        $("source-note").textContent = "Refresh failed. Keeping previously loaded results; they may be stale.";
        return;
      }
      renderMessage(doc, $("jobs"), `Jobs could not be loaded${detail}.`, () => run());
      $("result-count").textContent = "Could not load jobs";
    }).finally(() => {
      if (my === seq) $("jobs").removeAttribute("aria-busy");
    });
    return idle;
  }

  function commit(next, { push = true, scroll = false } = {}) {
    state = next;
    writeUrl(push);
    syncControls();
    const p = run();
    if (scroll) {
      const top = $("result-count").getBoundingClientRect().top + win.scrollY - 16;
      if (win.scrollY > top) win.scrollTo({ top });
    }
    return p;
  }

  // ----- events -----
  $("facets").addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches('input[type="checkbox"][data-group]')) commit(toggle(state, t.dataset.group, t.value));
    else if (t.name === "posted_within") commit(update(state, { posted_within: t.value ? Number(t.value) : null }));
    else if (t.id === "has_salary") commit(update(state, { has_salary: t.checked ? true : null }));
    else if (t.id === "hide_stalled") commit(update(state, { hide_stalled: t.checked }));
    else if (t.id === "salary_currency" || t.id === "salary_period") commit(update(state, { [t.id]: t.value || null }));
    else if (t.id === "salary_min" || t.id === "salary_max") {
      const v = t.value === "" ? null : Number(t.value);
      commit(update(state, { [t.id]: Number.isFinite(v) && v >= 0 ? v : null }));
    }
  });
  $("facets").addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset && t.dataset.filterFor) { filterText[t.dataset.filterFor] = t.value; renderFacets(); }
  });
  $("facets").addEventListener("click", (e) => {
    const b = e.target.closest("[data-more-for]");
    if (!b) return;
    const g = b.dataset.moreFor;
    if (expanded.has(g)) expanded.delete(g); else expanded.add(g);
    renderFacets();
  });
  $("chips").addEventListener("click", (e) => {
    const c = e.target.closest(".chip");
    if (!c) return;
    const k = c.dataset.kind;
    if (k === "filter") commit(toggle(state, c.dataset.group, c.dataset.value));
    else if (k === "q") { $("q").value = ""; commit(update(state, { q: "", sort: null })); }
    else if (k === "salary") {
      commit(update(state, { salary_currency: null, salary_period: null, salary_min: null, salary_max: null }));
    }
    else if (k === "status") commit(update(state, { status: "classified" }));
    else commit(update(state, { [k]: null }));
  });
  $("clear-all").addEventListener("click", () => {
    $("q").value = "";
    commit(parseState(""));
  });
  $("q").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => commit(update(state, { q: $("q").value.slice(0, 200) }), { push: false }), SEARCH_DELAY);
  });
  // The search row is a <form> so browser agents can drive it declaratively (WebMCP toolname/toolautosubmit):
  // a submit applies the fields in place instead of navigating.
  const form = doc.getElementById("board-form");
  if (form) {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      clearTimeout(timer);
      const sort = SORTS.includes($("sort").value) ? $("sort").value : null;
      commit(stateFromFields(update(state, { q: $("q").value.slice(0, 200), sort }), quickFields()));
    });
  }
  // People change one quick filter at a time; each change applies at once, like the sidebar.
  for (const id of [...QUICK.map((g) => `qf-${g}`), "qf-posted_within", "qf-hide_stalled"]) {
    $(id).addEventListener("change", () => commit(stateFromFields(state, quickFields())));
  }
  $("q").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { clearTimeout(timer); commit(update(state, { q: $("q").value.slice(0, 200) }), { push: false }); }
  });
  $("sort").addEventListener("change", () => commit(update(state, { sort: $("sort").value })));
  $("status").addEventListener("change", () => commit(update(state, { status: $("status").value })));
  const goPage = (n, scroll) => {
    const pages = lastBody ? Math.max(1, lastBody.meta.pages) : 1;
    n = Math.min(Math.max(1, n), pages);
    if (n !== state.page) commit(update(state, { page: n }), { scroll });
  };
  $("prev").addEventListener("click", () => goPage(state.page - 1, true));
  $("next").addEventListener("click", () => goPage(state.page + 1, true));
  $("page").addEventListener("change", () => goPage(Number($("page").value), true));
  $("page").addEventListener("input", () => {
    $("page-label").textContent = `Page ${fmt(Number($("page").value))} of ${fmt(Number($("page").max))}`;
  });

  // mobile drawer
  const setDrawer = (open) => {
    doc.body.classList.toggle("drawer-open", open);
    $("filters-toggle").setAttribute("aria-expanded", String(open));
    if (open) $("filters-close").focus(); else $("filters-toggle").focus();
  };
  $("filters-toggle").addEventListener("click", () => setDrawer(!doc.body.classList.contains("drawer-open")));
  $("filters-close").addEventListener("click", () => setDrawer(false));
  doc.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && doc.body.classList.contains("drawer-open")) setDrawer(false);
    const a = doc.activeElement;
    const typing = a && /^(input|textarea|select)$/i.test(a.tagName);
    if (e.key === "/" && !typing) { e.preventDefault(); $("q").focus(); }
    if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey) {
      if (e.key === "ArrowRight") goPage(state.page + 1, true);
      if (e.key === "ArrowLeft") goPage(state.page - 1, true);
    }
  });

  win.addEventListener("popstate", () => {
    state = parseState(win.location.search);
    $("q").value = state.q;
    syncControls();
    run();
  });

  $("copy-view").addEventListener("click", function () {
    const text = win.location.href.split("#")[0];
    const btn = this;
    const done = () => { const t = btn.textContent; btn.textContent = "Copied"; setTimeout(() => { btn.textContent = t; }, 1400); };
    if (win.navigator.clipboard) win.navigator.clipboard.writeText(text).then(done, () => win.prompt("Copy this:", text));
    else win.prompt("Copy this:", text);
  });
  $("export").addEventListener("click", async () => {
    const rows = await source.allMatches(state);
    const cell = (v) => { v = String(v == null ? "" : v); return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; };
    const head = ["title", "company", "location", "category", "specialty", "seniority", "work_mode", "salary_min",
      "salary_max", "salary_currency", "salary_period", "visa_sponsorship", "posted_date", "apply_url"];
    const lines = [head.join(",")].concat(rows.map((j) => [j.title, j.company, j.location, j.category_label,
      j.subcategory_label, j.seniority, j.work_mode, j.salary && j.salary.min, j.salary && j.salary.max,
      j.salary && j.salary.currency, j.salary && j.salary.period, j.visa_sponsorship, j.posted_at, j.apply_url]
      .map(cell).join(",")));
    const a = doc.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" }));
    a.download = `jobs-${new Date().toISOString().slice(0, 10)}.csv`;
    doc.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });

  // Poll metadata only; request job rows when the revision changes or recovering
  // from a snapshot. Hidden tabs do no background work.
  let polling = false, disposed = false, revision = null;
  async function checkFreshness() {
    if (disposed || polling || doc.hidden || typeof source.status !== "function") return;
    polling = true;
    try {
      const status = await source.status(AbortSignal.timeout(8000));
      if (disposed) return;
      const seenRevision = lastBody?.meta?.data_revision ?? revision;
      const changed = seenRevision !== null && seenRevision !== status.revision;
      revision = status.revision;
      sourceNote();
      if (changed || source.kind === "static") await run({ background: true });
      else if (lastBody) renderBody(lastBody);
    } catch { /* Failed status requests must not discard visible jobs. */ }
    finally { polling = false; }
  }
  const refreshButton = $("refresh-jobs");
  refreshButton?.addEventListener("click", async () => {
    await checkFreshness(); await run({ background: true });
  });
  const visible = () => { if (!doc.hidden) checkFreshness(); };
  doc.addEventListener("visibilitychange", visible);
  const refreshTimer = typeof source.status === "function" ? win.setInterval(checkFreshness, 60000) : null;
  writeUrl(false); // canonical form (also rewrites links shared before the CS filters)
  syncControls();
  run().then(checkFreshness);
  if (typeof win.fetch === "function") {  // logos arrive after the first paint; rows re-render once with them
    loadKnownLogos(win.fetch.bind(win)).then(() => { if (lastBody) renderResults(doc, $("jobs"), lastBody.results, now()); });
  }
  return { getState: () => state, whenIdle: () => idle, rerun: run, checkFreshness,
    dispose() { disposed = true; controller?.abort(); clearTimeout(timer);
      if (refreshTimer !== null) win.clearInterval(refreshTimer);
      doc.removeEventListener("visibilitychange", visible); } };
}
