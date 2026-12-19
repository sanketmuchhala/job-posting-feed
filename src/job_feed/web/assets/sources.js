// Sources page: the full org inventory from sources.json.
(function () {
  var F = window.Feed, esc = F.esc, ROWS = [], view = "";
  var HEALTH = { healthy: "pill-green", stale: "pill-amber", degraded: "pill-red", error: "pill-red", non_feed: "", pending: "" };
  var FORMAT = { category_5col: "5-column", h1b_7col: "H1B 7-column", directory: "directory", unrelated: "unrelated", unsupported: "unsupported" };

  function cadence(h) { return h == null ? "—" : h < 48 ? h.toFixed(1) + " h" : (h / 24).toFixed(1) + " d"; }
  function isFeed(s) { return s.classification === "category_5col" || s.classification === "h1b_7col"; }
  function isProblem(s) { return s.health_status === "degraded" || s.health_status === "error" || s.is_stale
    || s.classification === "unsupported" || s.malformed_row_count > 0; }

  function row(s) {
    var url = F.safeUrl(s.html_url);
    var name = url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(s.name) + "</a>" : esc(s.name);
    var sub = [];
    if (s.category && s.category !== "unknown") sub.push(esc(s.category));
    if (s.role_track && s.role_track !== "unknown") sub.push(esc(s.role_track.replace("_", " ")));
    if (!isFeed(s)) sub.push(esc(s.classification_reason));
    if (s.last_error) sub.push('<span style="color:var(--red-text)">' + esc(s.last_error) + "</span>");
    if (s.malformed_row_count) sub.push(esc(s.malformed_row_count + " malformed rows"));
    var health = s.health_status === "non_feed" ? "not a feed" : s.health_status;
    return "<tr><td>" + name + (sub.length ? '<span class="cell-sub">' + sub.join(" · ") + "</span>" : "") + "</td>"
      + '<td><span class="pill">' + esc(FORMAT[s.classification] || s.classification) + "</span></td>"
      + '<td><span class="pill ' + (HEALTH[s.health_status] || "") + '">' + esc(health) + "</span></td>"
      + '<td class="num">' + (isFeed(s) ? F.fmtInt(s.rows_parsed) : "—") + "</td>"
      + '<td class="num">' + (isFeed(s) ? F.fmtInt(s.active_listings) : "—") + "</td>"
      + '<td title="' + esc(F.localTime(s.last_readme_commit_at)) + '">' + esc(F.ago(s.last_readme_commit_at)) + "</td>"
      + '<td class="num">' + esc(cadence(s.readme_update_interval_hours)) + "</td>"
      + '<td><span class="cell-sub" style="margin:0">' + esc(s.license_spdx || "none") + " · " + esc(s.reuse_status.replace(/_/g, " ")) + "</span></td></tr>";
  }

  function render() {
    var list = ROWS.filter(function (s) {
      return !view || (view === "feed" && isFeed(s)) || (view === "other" && !isFeed(s)) || (view === "problem" && isProblem(s));
    });
    document.getElementById("sources").innerHTML = list.length ? list.map(row).join("")
      : '<tr><td colspan="8" class="empty">Nothing here.</td></tr>';
  }

  document.getElementById("source-tabs").addEventListener("click", function (e) {
    var b = e.target.closest(".filter-tab"); if (!b) return;
    view = b.getAttribute("data-view");
    Array.prototype.forEach.call(this.children, function (t) { t.classList.toggle("active", t === b); });
    render();
  });

  Promise.all([F.json("manifest.json"), F.json("sources.json")]).then(function (r) {
    F.banner(r[0]);
    ROWS = r[1].sources.slice().sort(function (a, b) {
      return (isFeed(b) - isFeed(a)) || a.name.localeCompare(b.name);
    });
    render();
  }).catch(function (err) {
    F.banner(null, err);
    document.getElementById("sources").innerHTML = '<tr><td colspan="8" class="empty">No feed data yet.</td></tr>';
  });
})();
