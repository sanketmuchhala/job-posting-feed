// Shared helpers for the local dashboard: data loading, the freshness banner, safe rendering.
// Everything shown comes from upstream READMEs, so all text is escaped and only http(s) links are kept.
window.Feed = (function () {
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return ESC[c]; }); }
  function safeUrl(u) { return /^https?:\/\//i.test(u || "") ? u : null; }
  function fmtInt(n) { return Number(n || 0).toLocaleString("en-US"); }

  function json(name) {
    return fetch("data/" + name, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(name + ": HTTP " + r.status);
      return r.json();
    });
  }

  function ago(iso) {
    if (!iso) return "—";
    var s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 0) s = 0;
    if (s < 90) return "just now";
    if (s < 5400) return Math.round(s / 60) + " min ago";
    if (s < 172800) return Math.round(s / 3600) + " h ago";
    return Math.round(s / 86400) + " days ago";
  }

  function hoursSince(iso) { return (Date.now() - new Date(iso).getTime()) / 3600000; }

  function localTime(iso) {
    if (!iso) return "—";
    return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function banner(manifest, error) {
    var el = document.getElementById("banner");
    if (!el) return;
    el.classList.remove("is-loading", "state-fresh", "state-stale", "state-missing");
    el.removeAttribute("aria-busy");
    var title = el.querySelector(".banner-title"), sub = el.querySelector(".banner-sub"),
        meta = el.querySelector(".banner-meta");
    if (!manifest) {
      el.classList.add("state-missing");
      title.textContent = "No feed data yet";
      sub.innerHTML = "Run <code>uv run job-feed sync --state-file state/collector-state.json --out-dir out</code>, then reload. "
        + (error ? "(" + esc(error.message || error) + ")" : "");
      meta.textContent = "";
      return;
    }
    var c = manifest.counts, h = hoursSince(manifest.generated_at), stale = h > manifest.stale_after_hours;
    el.classList.add(stale ? "state-stale" : "state-fresh");
    title.textContent = stale ? "Feed is " + Math.round(h) + " hours old" : "Feed is current";
    var feeds = c.sources_total - c.sources_non_feed;
    sub.textContent = fmtInt(c.active_listings) + " active listings · " + (c.sources_healthy + c.sources_stale)
      + " of " + feeds + " job sources readable" + (c.sources_degraded ? " · " + c.sources_degraded + " degraded" : "")
      + (stale ? " · run a sync to refresh" : "");
    meta.innerHTML = "<div>Generated " + esc(localTime(manifest.generated_at)) + " (" + esc(ago(manifest.generated_at))
      + ")</div><div>" + esc(manifest.schedule_label) + "</div>";
  }

  return { esc: esc, safeUrl: safeUrl, fmtInt: fmtInt, json: json, ago: ago, localTime: localTime, banner: banner };
})();
