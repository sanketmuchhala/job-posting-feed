// Light/dark theme, shared with rtx-tracker and sanketmuchhala.com: the saved choice,
// else the OS setting, applied before first paint. Adds a toggle to the header
// and the T shortcut.
(function () {
  var KEY = "theme";
  var root = document.documentElement;
  try {
    var saved = localStorage.getItem(KEY);
    root.setAttribute("data-theme", saved === "light" || saved === "dark" ? saved
      : (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  } catch (e) {
    root.setAttribute("data-theme", "light");
  }

  function toggle() {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem(KEY, next); } catch (e) { /* private mode */ }
  }

  var moon = '<svg class="theme-icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
  var sun = '<svg class="theme-icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';

  document.addEventListener("DOMContentLoaded", function () {
    var actions = document.querySelector(".header-actions");
    if (actions && !actions.querySelector(".theme-toggle")) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "theme-toggle";
      button.title = "Toggle theme (T)";
      button.setAttribute("aria-label", "Toggle light and dark theme");
      button.innerHTML = moon + sun;
      button.addEventListener("click", toggle);
      actions.appendChild(button);
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key.toLowerCase() !== "t" || e.metaKey || e.ctrlKey || e.altKey) return;
    var el = document.activeElement;
    if (el && (el.isContentEditable || /^(input|textarea|select)$/i.test(el.tagName))) return;
    toggle();
  });
})();
