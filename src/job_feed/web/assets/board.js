// Job board: one compact file of every open job, filtered in the browser.
// Text comes from upstream READMEs: everything is escaped and only http(s) links are kept.
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return ESC[c]; }); }
  function fmt(n) { return Number(n).toLocaleString("en-US"); }
  var STATES = { AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado",
    CT: "Connecticut", DE: "Delaware", DC: "District of Columbia", FL: "Florida", GA: "Georgia", HI: "Hawaii",
    ID: "Idaho", IL: "Illinois", IN: "Indiana", IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana",
    ME: "Maine", MD: "Maryland", MA: "Massachusetts", MI: "Michigan", MN: "Minnesota", MS: "Mississippi",
    MO: "Missouri", MT: "Montana", NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey",
    NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota", OH: "Ohio", OK: "Oklahoma",
    OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina", SD: "South Dakota",
    TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia", WA: "Washington",
    WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming", PR: "Puerto Rico" };
  var NAME_TO_CODE = {};
  Object.keys(STATES).forEach(function (k) { NAME_TO_CODE[STATES[k].toLowerCase()] = k; });

  var JOBS = [], CATS = [], ROLES = [], FRONT = -1, matches = [], PAGE = 25, page = 1, track = "", hiddenCount = 0;
  var today = new Date(); today.setHours(0, 0, 0, 0);

  function statesOf(loc, work) {
    var out = {}, m, re = /,\s*([A-Z]{2})\b/g;
    while ((m = re.exec(loc))) if (STATES[m[1]]) out[m[1]] = 1;
    var re2 = /,\s*([A-Za-z ]+?)(?:,|;|$)/g;
    while ((m = re2.exec(loc))) { var c = NAME_TO_CODE[m[1].trim().toLowerCase()]; if (c) out[c] = 1; }
    if (/remote/i.test(loc) || /remote/i.test(work)) out.REMOTE = 1;
    return out;
  }

  function load(data) {
    var c = data.columns, at = {};
    c.forEach(function (name, i) { at[name] = i; });
    CATS = data.categories;
    ROLES = data.roles;
    ROLES.forEach(function (r, i) { if (data.hidden_by_default.indexOf(r[0]) >= 0) FRONT = i; });
    JOBS = data.jobs.map(function (r) {
      var j = { title: r[at.title], company: r[at.company], location: r[at.location], work: r[at.work_model],
        level: r[at.level], posted: r[at.posted], url: r[at.url], tracks: r[at.tracks], cat: r[at.category],
        sponsor: r[at.sponsorship], first: r[at.first_seen], isNew: r[at.is_new], role: r[at.role] };
      var d = j.posted || j.first.slice(0, 10);
      j.days = Math.floor((today - new Date(d + "T00:00:00")) / 86400000);
      j.hay = (j.title + " " + j.company + " " + j.location).toLowerCase();
      j.states = statesOf(j.location, j.work);
      return j;
    });
  }

  // ----- filters, mirrored in the URL so a filtered view is a shareable link -----
  var FIELDS = ["q", "role", "state", "work", "posted", "sponsor", "sort"];
  function readUrl() {
    var p = new URLSearchParams(location.search);
    FIELDS.forEach(function (f) { if (p.has(f)) $(f).value = p.get(f); });
    $("frontline").checked = p.get("hourly") === "1";
    page = Number(p.get("page")) || 1;
    setTrack(p.get("type") || "");
  }
  function writeUrl() {
    var p = new URLSearchParams();
    FIELDS.forEach(function (f) { var v = $(f).value; if (v && !(f === "sort" && v === "posted")) p.set(f, v); });
    if (track) p.set("type", track);
    if ($("frontline").checked) p.set("hourly", "1");
    if (page > 1) p.set("page", page);
    var qs = p.toString();
    history.replaceState(null, "", qs ? "?" + qs : location.pathname);
    $("reset").hidden = !qs;
  }
  function setTrack(t) {
    track = t;
    Array.prototype.forEach.call($("track-tabs").children, function (b) {
      b.classList.toggle("active", b.getAttribute("data-track") === t);
    });
  }

  function passes(j, f) {
    if (track === "internship" && !(j.tracks & 1)) return false;
    if (track === "new_grad" && !(j.tracks & 2)) return false;
    if (track === "h1b" && j.sponsor !== 1 && j.sponsor !== 2) return false;
    if (f.role !== "") { if (ROLES[j.role][0] !== f.role) return false; }
    else if (!f.frontline && j.role === FRONT) { f.hidden++; return false; }
    if (f.state && !j.states[f.state]) return false;
    if (f.work && j.work.toLowerCase() !== f.work) return false;
    if (f.posted && !(j.days <= f.posted)) return false;
    if (f.sponsor === "explicit" && j.sponsor !== 2) return false;
    if (f.sponsor === "any" && j.sponsor !== 1 && j.sponsor !== 2) return false;
    for (var i = 0; i < f.terms.length; i++) if (j.hay.indexOf(f.terms[i]) < 0) return false;
    return true;
  }

  function apply(keepPage) {
    keepPage = keepPage === true;
    var q = $("q").value.trim().toLowerCase();
    var f = { terms: q ? q.split(/\s+/) : [], role: $("role").value, frontline: $("frontline").checked, hidden: 0,
      state: $("state").value,
      work: $("work").value, posted: Number($("posted").value) || 0, sponsor: $("sponsor").value };
    matches = JOBS.filter(function (j) { return passes(j, f); });
    if ($("sort").value === "company") {
      matches.sort(function (a, b) { return a.company.localeCompare(b.company) || a.title.localeCompare(b.title); });
    }
    var maxPage = Math.max(1, Math.ceil(matches.length / PAGE));
    page = keepPage ? Math.min(Math.max(1, page), maxPage) : 1;
    render(false);
    hiddenCount = f.hidden;
    $("result-count").textContent = fmt(matches.length) + (matches.length === 1 ? " job" : " jobs")
      + (hiddenCount ? " · " + fmt(hiddenCount) + " hourly & retail hidden" : "");
    $("export").hidden = !matches.length;
    writeUrl();
  }

  function postedLabel(j) {
    if (!j.posted) return "";
    if (j.days <= 0) return "Today";
    if (j.days === 1) return "Yesterday";
    if (j.days < 30) return j.days + "d ago";
    return new Date(j.posted + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function row(j) {
    var url = /^https?:\/\//i.test(j.url) ? j.url : null;
    var title = url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(j.title) + "</a>" : esc(j.title);
    var tags = [];
    if (j.isNew && (Date.now() - new Date(j.first)) < 86400000) tags.push('<span class="pill pill-green">New</span>');
    if (j.sponsor === 2) tags.push('<span class="pill pill-green">H1B stated</span>');
    else if (j.sponsor === 1) tags.push('<span class="pill pill-amber">H1B sponsored before</span>');
    if (j.tracks & 1) tags.push('<span class="pill">Internship</span>');
    if (j.tracks & 2) tags.push('<span class="pill">New grad</span>');
    if (j.work) tags.push('<span class="pill">' + esc(j.work) + "</span>");
    if (j.level) tags.push('<span class="pill">' + esc(j.level) + "</span>");
    if (j.role >= 0) tags.push('<span class="pill pill-blue">' + esc(ROLES[j.role][1]) + "</span>");
    return '<li class="job"><div><div class="job-title">' + title + '</div><div class="job-sub">' + esc(j.company)
      + (j.location ? '<span class="sep">/</span>' + esc(j.location.replace(/; /g, " · ")) : "") + "</div></div>"
      + '<div class="job-side">' + (url ? '<a class="btn apply" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Apply</a>' : "")
      + '<span class="job-date">' + esc(postedLabel(j)) + "</span></div>"
      + '<div class="job-tags">' + tags.join("") + "</div></li>";
  }

  function render(scroll) {
    var pages = Math.max(1, Math.ceil(matches.length / PAGE));
    if (!matches.length) {
      $("jobs").innerHTML = '<li class="empty">No jobs match these filters. Try clearing one.</li>';
    } else {
      $("jobs").innerHTML = matches.slice((page - 1) * PAGE, page * PAGE).map(row).join("");
    }
    $("pager").hidden = pages <= 1;
    $("page").max = pages;
    $("page").value = page;
    $("page").style.setProperty("--fill", (pages > 1 ? (page - 1) / (pages - 1) * 100 : 0) + "%");
    $("page-label").textContent = "Page " + fmt(page) + " of " + fmt(pages);
    $("prev").disabled = page <= 1;
    $("next").disabled = page >= pages;
    if (scroll) {
      var top = $("result-count").getBoundingClientRect().top + window.scrollY - 16;
      if (window.scrollY > top) window.scrollTo({ top: top });
    }
  }
  function goPage(n, scroll) {
    var pages = Math.max(1, Math.ceil(matches.length / PAGE));
    n = Math.min(Math.max(1, n), pages);
    if (n === page && !scroll) return;
    page = n; render(scroll); writeUrl();
  }

  function fillSelects() {
    var roleCount = {}, stateCount = {};
    JOBS.forEach(function (j) {
      roleCount[j.role] = (roleCount[j.role] || 0) + 1;
      Object.keys(j.states).forEach(function (s) { stateCount[s] = (stateCount[s] || 0) + 1; });
    });
    $("role").innerHTML = '<option value="">All roles</option>' + ROLES.map(function (r, i) {
      return roleCount[i] ? '<option value="' + esc(r[0]) + '">' + esc(r[1]) + " (" + fmt(roleCount[i]) + ")</option>" : "";
    }).join("");
    var states = Object.keys(stateCount).filter(function (s) { return s !== "REMOTE"; })
      .sort(function (a, b) { return STATES[a].localeCompare(STATES[b]); });
    $("state").innerHTML = '<option value="">Anywhere</option>'
      + (stateCount.REMOTE ? '<option value="REMOTE">Remote (' + fmt(stateCount.REMOTE) + ")</option>" : "")
      + states.map(function (s) { return '<option value="' + s + '">' + esc(STATES[s]) + " (" + fmt(stateCount[s]) + ")</option>"; }).join("");
  }

  function header(data) {
    var gen = new Date(data.generated_at), pro = JOBS.filter(function (j) { return j.role !== FRONT; }).length;
    $("updated").textContent = "Updated " + gen.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    $("summary").textContent = fmt(pro) + " open internship, new-grad and H1B jobs from " + data.counts.sources
      + " GitHub job lists, sorted by role and refreshed hourly";
  }

  // ----- export and import -----
  function csvCell(v) { v = String(v == null ? "" : v); return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; }
  function exportCsv() {
    var head = ["title", "company", "location", "role", "job_type", "work_model", "level", "posted_date", "h1b_sponsorship", "url"];
    var lines = [head.join(",")].concat(matches.map(function (j) {
      var type = [j.tracks & 1 ? "internship" : "", j.tracks & 2 ? "new grad" : ""].filter(Boolean).join("; ");
      var sp = j.sponsor === 2 ? "stated in posting" : j.sponsor === 1 ? "sponsored before" : "";
      return [j.title, j.company, j.location, ROLES[j.role][1], type, j.work, j.level, j.posted, sp, j.url].map(csvCell).join(",");
    }));
    var blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "jobs-" + new Date().toISOString().slice(0, 10) + ".csv";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }
  function copy(text, btn) {
    var done = function () { var t = btn.textContent; btn.textContent = "Copied"; setTimeout(function () { btn.textContent = t; }, 1400); };
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () { window.prompt("Copy this:", text); });
    else window.prompt("Copy this:", text);
  }
  Array.prototype.forEach.call(document.querySelectorAll(".import-url code[data-path]"), function (code) {
    var url = new URL(code.getAttribute("data-path"), location.href.split(/[?#]/)[0]).href;
    code.textContent = url;
    code.parentNode.querySelector(".copy").addEventListener("click", function () { copy(url, this); });
  });
  $("copy-view").addEventListener("click", function () { copy(location.href.split("#")[0], this); });
  $("export").addEventListener("click", exportCsv);
  $("export-2").addEventListener("click", exportCsv);

  var timer;
  $("q").addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(apply, 120); });
  ["sort", "role", "state", "work", "posted", "sponsor", "frontline"].forEach(function (id) { $(id).addEventListener("change", apply); });
  $("track-tabs").addEventListener("click", function (e) {
    var b = e.target.closest(".filter-tab"); if (!b) return;
    setTrack(b.getAttribute("data-track")); apply();
  });
  $("reset").addEventListener("click", function () {
    FIELDS.forEach(function (f) { $(f).value = f === "sort" ? "posted" : ""; });
    $("frontline").checked = false;
    setTrack(""); apply();
  });
  $("prev").addEventListener("click", function () { goPage(page - 1, true); });
  $("next").addEventListener("click", function () { goPage(page + 1, true); });
  $("page").addEventListener("input", function () { goPage(Number(this.value), false); });
  $("page").addEventListener("change", function () { goPage(Number(this.value), true); });
  document.addEventListener("keydown", function (e) {
    var t = e.target.tagName;
    if (t === "INPUT" && e.target.type !== "range" || t === "SELECT" || t === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target.type === "range") return;
    if (e.key === "ArrowRight") goPage(page + 1, true);
    else if (e.key === "ArrowLeft") goPage(page - 1, true);
  });
  document.addEventListener("keydown", function (e) {
    var el = document.activeElement;
    if (e.key === "/" && !(el && /^(input|textarea|select)$/i.test(el.tagName))) { e.preventDefault(); $("q").focus(); }
  });

  fetch("data/jobs.json", { cache: "no-cache" }).then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }).then(function (data) {
    load(data);
    fillSelects();
    readUrl();
    header(data);
    apply(true);
  }).catch(function () {
    $("jobs").innerHTML = '<li class="empty">The job list could not be loaded. Try again in a minute.</li>';
    $("result-count").textContent = "";
  });
})();
