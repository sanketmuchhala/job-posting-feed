// Jobs page: load every shard (newest first), then filter in memory. 40k rows filter in a few ms.
(function () {
  var F = window.Feed, esc = F.esc;
  var ALL = [], shown = 0, PAGE = 100, matches = [], track = "";
  var $ = function (id) { return document.getElementById(id); };
  var TODAY = new Date(); TODAY.setHours(0, 0, 0, 0);

  function prepare(x) {
    var tracks = {}, cats = {};
    (x.sources || []).forEach(function (m) {
      tracks[m.role_track] = 1;
      if (m.category && m.category !== "unknown") cats[m.category] = 1;
    });
    x._tracks = tracks;
    x._cats = Object.keys(cats);
    x._hay = (x.title + " " + x.company + " " + x.location).toLowerCase();
    x._posted = x.posted_date || (x.first_seen_at || "").slice(0, 10);
    x._days = Math.floor((TODAY - new Date(x._posted + "T00:00:00")) / 86400000);
    return x;
  }

  function passes(x, f) {
    if (!f.removed && !x.is_active_upstream) return false;
    if (f.newOnly && x.is_baseline_record) return false;
    if (track === "h1b") { if (x.sponsorship !== "explicit" && x.sponsorship !== "historical") return false; }
    else if (track && !x._tracks[track]) return false;
    if (f.cat && x._cats.indexOf(f.cat) < 0) return false;
    if (f.work && x.work_model.toLowerCase() !== f.work) return false;
    if (f.posted && !(x._days <= f.posted)) return false;
    if (f.sponsor === "explicit" && x.sponsorship !== "explicit") return false;
    if (f.sponsor === "h1b" && x.sponsorship !== "explicit" && x.sponsorship !== "historical") return false;
    if (f.terms.length) {
      for (var i = 0; i < f.terms.length; i++) if (x._hay.indexOf(f.terms[i]) < 0) return false;
    }
    return true;
  }

  function sorter(kind) {
    if (kind === "company") return function (a, b) { return a.company.localeCompare(b.company) || a.title.localeCompare(b.title); };
    if (kind === "found") return function (a, b) { return a.first_seen_at < b.first_seen_at ? 1 : a.first_seen_at > b.first_seen_at ? -1 : 0; };
    return function (a, b) { return a._posted < b._posted ? 1 : a._posted > b._posted ? -1 : (a.first_seen_at < b.first_seen_at ? 1 : -1); };
  }

  function postedLabel(x) {
    if (!x.posted_date) return "date unknown";
    if (x._days <= 0) return "today";
    if (x._days === 1) return "yesterday";
    if (x._days < 30) return x._days + " days ago";
    return x.posted_date;
  }

  function pills(x) {
    var out = [];
    if (!x.is_active_upstream) out.push('<span class="pill pill-red">removed upstream</span>');
    if (x.sponsorship === "explicit") out.push('<span class="pill pill-green">H1B stated</span>');
    else if (x.sponsorship === "historical") out.push('<span class="pill pill-amber">H1B sponsored before</span>');
    if (x._tracks.internship) out.push('<span class="pill">Internship</span>');
    if (x._tracks.new_grad) out.push('<span class="pill">New grad</span>');
    if (x.work_model && x.work_model !== "unknown") out.push('<span class="pill">' + esc(x.work_model) + "</span>");
    if (x.level && x.level !== "unknown") out.push('<span class="pill">' + esc(x.level) + "</span>");
    x._cats.slice(0, 2).forEach(function (c) { out.push('<span class="pill pill-blue">' + esc(c) + "</span>"); });
    if (!x.is_baseline_record && x.is_active_upstream && (Date.now() - new Date(x.first_seen_at)) < 86400000)
      out.push('<span class="pill pill-green">new</span>');
    if ((x.sources || []).some(function (m) { return m.source_is_stale; })) out.push('<span class="pill">stale source</span>');
    return out.join("");
  }

  function row(x) {
    var url = F.safeUrl(x.url);
    var title = url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(x.title) + "</a>" : esc(x.title);
    var loc = x.locations && x.locations.length > 1 ? x.locations.join(" · ") : x.location;
    return '<li class="job' + (x.is_active_upstream ? "" : " is-inactive") + '">'
      + '<div><div class="job-title">' + title + '</div><div class="job-sub">' + esc(x.company)
      + '<span class="sep">/</span>' + esc(loc) + "</div></div>"
      + '<div class="job-side"><span class="job-date" title="Found ' + esc(F.localTime(x.first_seen_at)) + '">'
      + esc(postedLabel(x)) + "</span></div>"
      + '<div class="job-tags">' + pills(x) + "</div></li>";
  }

  function filters() {
    var q = $("q").value.trim().toLowerCase();
    return {
      terms: q ? q.split(/\s+/) : [], cat: $("category").value, work: $("work").value.toLowerCase(),
      posted: Number($("posted").value) || 0, sponsor: $("sponsor").value,
      newOnly: $("new-only").checked, removed: $("show-removed").checked,
    };
  }

  function apply() {
    var f = filters();
    matches = ALL.filter(function (x) { return passes(x, f); }).sort(sorter($("sort").value));
    shown = 0;
    $("jobs").innerHTML = "";
    more();
    $("result-count").textContent = F.fmtInt(matches.length) + " of " + F.fmtInt(ALL.length);
  }

  function more() {
    var next = matches.slice(shown, shown + PAGE);
    if (!matches.length) $("jobs").innerHTML = '<li class="empty">No listings match these filters.</li>';
    else $("jobs").insertAdjacentHTML("beforeend", next.map(row).join(""));
    shown += next.length;
    $("more").hidden = shown >= matches.length;
  }

  function stats(m) {
    var c = m.counts;
    var items = [["Active", c.active_listings], ["New this week", c.recent_7d_listings],
                 ["Removed, kept 90d", c.archived_listings], ["Job sources", c.sources_total - c.sources_non_feed]];
    $("stats").innerHTML = items.map(function (it) {
      return '<div class="stat"><div class="stat-label">' + esc(it[0]) + '</div><div class="stat-value">' + F.fmtInt(it[1]) + "</div></div>";
    }).join("");
  }

  function fillCategories() {
    var seen = {};
    ALL.forEach(function (x) { x._cats.forEach(function (c) { seen[c] = (seen[c] || 0) + 1; }); });
    var sel = $("category"), cur = sel.value;
    sel.innerHTML = '<option value="">All categories</option>' + Object.keys(seen).sort().map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + " (" + F.fmtInt(seen[c]) + ")</option>";
    }).join("");
    sel.value = cur;
  }

  var timer;
  function later() { clearTimeout(timer); timer = setTimeout(apply, 120); }
  ["q"].forEach(function (id) { $(id).addEventListener("input", later); });
  ["sort", "category", "work", "posted", "sponsor", "new-only", "show-removed"].forEach(function (id) {
    $(id).addEventListener("change", apply);
  });
  $("track-tabs").addEventListener("click", function (e) {
    var b = e.target.closest(".filter-tab"); if (!b) return;
    track = b.getAttribute("data-track");
    Array.prototype.forEach.call(this.children, function (t) { t.classList.toggle("active", t === b); });
    apply();
  });
  $("more").addEventListener("click", more);
  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && document.activeElement !== $("q")) { e.preventDefault(); $("q").focus(); }
  });

  F.json("manifest.json").then(function (m) {
    F.banner(m);
    stats(m);
    var shards = m.files.job_shards, loaded = 0;
    if (!shards.length) { apply(); return; }
    function next(i) {
      if (i >= shards.length) { $("load-state").textContent = F.fmtInt(ALL.length) + " listings loaded"; return; }
      $("load-state").textContent = "Loading shard " + (i + 1) + " of " + shards.length + "…";
      return F.json(shards[i].name).then(function (doc) {
        doc.listings.forEach(function (x) { ALL.push(prepare(x)); });
        loaded++;
        if (loaded === 1 || loaded === shards.length || loaded % 8 === 0) { fillCategories(); apply(); }
        return next(i + 1);
      });
    }
    return next(0);
  }).catch(function (err) {
    F.banner(null, err);
    $("jobs").innerHTML = '<li class="empty">No feed data to show yet.</li>';
    $("result-count").textContent = "no data";
  });
})();
