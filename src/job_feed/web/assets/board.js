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

  var JOBS = [], CATS = [], matches = [], shown = 0, PAGE = 60, track = "";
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
    JOBS = data.jobs.map(function (r) {
      var j = { title: r[at.title], company: r[at.company], location: r[at.location], work: r[at.work_model],
        level: r[at.level], posted: r[at.posted], url: r[at.url], tracks: r[at.tracks], cat: r[at.category],
        sponsor: r[at.sponsorship], first: r[at.first_seen], isNew: r[at.is_new] };
      var d = j.posted || j.first.slice(0, 10);
      j.days = Math.floor((today - new Date(d + "T00:00:00")) / 86400000);
      j.hay = (j.title + " " + j.company + " " + j.location).toLowerCase();
      j.states = statesOf(j.location, j.work);
      return j;
    });
  }

  // ----- filters, mirrored in the URL so a filtered view is a shareable link -----
  var FIELDS = ["q", "category", "state", "work", "posted", "sponsor", "sort"];
  function readUrl() {
    var p = new URLSearchParams(location.search);
    FIELDS.forEach(function (f) { if (p.has(f)) $(f).value = p.get(f); });
    setTrack(p.get("type") || "");
  }
  function writeUrl() {
    var p = new URLSearchParams();
    FIELDS.forEach(function (f) { var v = $(f).value; if (v && !(f === "sort" && v === "posted")) p.set(f, v); });
    if (track) p.set("type", track);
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
    if (f.cat !== "" && j.cat !== Number(f.cat)) return false;
    if (f.state && !j.states[f.state]) return false;
    if (f.work && j.work.toLowerCase() !== f.work) return false;
    if (f.posted && !(j.days <= f.posted)) return false;
    if (f.sponsor === "explicit" && j.sponsor !== 2) return false;
    if (f.sponsor === "any" && j.sponsor !== 1 && j.sponsor !== 2) return false;
    for (var i = 0; i < f.terms.length; i++) if (j.hay.indexOf(f.terms[i]) < 0) return false;
    return true;
  }

  function apply() {
    var q = $("q").value.trim().toLowerCase();
    var f = { terms: q ? q.split(/\s+/) : [], cat: $("category").value, state: $("state").value,
      work: $("work").value, posted: Number($("posted").value) || 0, sponsor: $("sponsor").value };
    matches = JOBS.filter(function (j) { return passes(j, f); });
    if ($("sort").value === "company") {
      matches.sort(function (a, b) { return a.company.localeCompare(b.company) || a.title.localeCompare(b.title); });
    }
    shown = 0;
    $("jobs").innerHTML = "";
    more();
    $("result-count").textContent = fmt(matches.length) + (matches.length === 1 ? " job" : " jobs")
      + (matches.length !== JOBS.length ? " of " + fmt(JOBS.length) : "");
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
    if (j.cat >= 0) tags.push('<span class="pill pill-blue">' + esc(CATS[j.cat]) + "</span>");
    return '<li class="job"><div><div class="job-title">' + title + '</div><div class="job-sub">' + esc(j.company)
      + (j.location ? '<span class="sep">/</span>' + esc(j.location.replace(/; /g, " · ")) : "") + "</div></div>"
      + '<div class="job-side">' + (url ? '<a class="btn apply" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Apply</a>' : "")
      + '<span class="job-date">' + esc(postedLabel(j)) + "</span></div>"
      + '<div class="job-tags">' + tags.join("") + "</div></li>";
  }

  function more() {
    if (!matches.length) {
      $("jobs").innerHTML = '<li class="empty">No jobs match these filters. Try clearing one.</li>';
      $("more").hidden = true;
      return;
    }
    var next = matches.slice(shown, shown + PAGE);
    $("jobs").insertAdjacentHTML("beforeend", next.map(row).join(""));
    shown += next.length;
    $("more").hidden = shown >= matches.length;
    $("more").textContent = "Show more (" + fmt(matches.length - shown) + " left)";
  }

  function fillSelects() {
    var catCount = {}, stateCount = {};
    JOBS.forEach(function (j) {
      if (j.cat >= 0) catCount[j.cat] = (catCount[j.cat] || 0) + 1;
      Object.keys(j.states).forEach(function (s) { stateCount[s] = (stateCount[s] || 0) + 1; });
    });
    $("category").innerHTML = '<option value="">All fields</option>' + CATS.map(function (c, i) { return [c, i]; })
      .filter(function (p) { return catCount[p[1]]; })
      .sort(function (a, b) { return a[0].localeCompare(b[0]); })
      .map(function (p) { return '<option value="' + p[1] + '">' + esc(p[0]) + " (" + fmt(catCount[p[1]]) + ")</option>"; }).join("");
    var states = Object.keys(stateCount).filter(function (s) { return s !== "REMOTE"; })
      .sort(function (a, b) { return STATES[a].localeCompare(STATES[b]); });
    $("state").innerHTML = '<option value="">Anywhere</option>'
      + (stateCount.REMOTE ? '<option value="REMOTE">Remote (' + fmt(stateCount.REMOTE) + ")</option>" : "")
      + states.map(function (s) { return '<option value="' + s + '">' + esc(STATES[s]) + " (" + fmt(stateCount[s]) + ")</option>"; }).join("");
  }

  function stats(data) {
    var week = 0, intern = 0, grad = 0, h1b = 0;
    JOBS.forEach(function (j) {
      if (j.days <= 7) week++;
      if (j.tracks & 1) intern++;
      if (j.tracks & 2) grad++;
      if (j.sponsor === 1 || j.sponsor === 2) h1b++;
    });
    var items = [["Open jobs", JOBS.length], ["Posted this week", week], ["Internships", intern], ["New grad", grad],
                 ["H1B sponsors", h1b]];
    $("stats").innerHTML = items.map(function (it) {
      return '<div class="stat"><div class="stat-label">' + esc(it[0]) + '</div><div class="stat-value">'
        + fmt(it[1]) + "</div></div>";
    }).join("");
    var gen = new Date(data.generated_at);
    $("updated").textContent = "Updated " + gen.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    $("subtitle").textContent = fmt(JOBS.length) + " open internship, new-grad and H1B-sponsoring jobs from "
      + data.counts.sources + " GitHub job lists, updated hourly";
  }

  var timer;
  $("q").addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(apply, 120); });
  ["sort", "category", "state", "work", "posted", "sponsor"].forEach(function (id) { $(id).addEventListener("change", apply); });
  $("track-tabs").addEventListener("click", function (e) {
    var b = e.target.closest(".filter-tab"); if (!b) return;
    setTrack(b.getAttribute("data-track")); apply();
  });
  $("reset").addEventListener("click", function () {
    FIELDS.forEach(function (f) { $(f).value = f === "sort" ? "posted" : ""; });
    setTrack(""); apply();
  });
  $("more").addEventListener("click", more);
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
    stats(data);
    apply();
  }).catch(function () {
    $("jobs").innerHTML = '<li class="empty">The job list could not be loaded. Try again in a minute.</li>';
    $("result-count").textContent = "";
  });
})();
