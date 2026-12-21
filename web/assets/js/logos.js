// Company logos on the board. Logos are committed PNGs (scripts/fetch_logos.py) listed in assets/logos/index.json;
// the board asks only for logos on that list, so no image ever 404s. Everyone else gets their initial on a tile
// whose colour matches the one ingest/seo.py gives the same company on its pages.

import { el } from "./render.js";

let known = new Set();

export function setKnownLogos(keys) {
  known = new Set(Array.isArray(keys) ? keys.filter((k) => typeof k === "string") : []);
}

// Same rule as ingest.seo.slugify(company_slug, 80).
export function companyKey(slug) {
  const s = String(slug || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return s.slice(0, 80).replace(/-+$/, "") || "role";
}

// Same number as ingest.seo.hue(name).
export function hue(name) {
  let n = 0;
  [...String(name || "")].forEach((c, i) => { n += (i + 1) * c.codePointAt(0); });
  return n % 360;
}

export function logoTile(doc, company, slug, base = "assets/logos/") {
  const key = companyKey(slug);
  if (slug && known.has(key)) {
    return el(doc, "span", { class: "logo-tile has-logo" },
      el(doc, "img", { src: `${base}${key}.png`, alt: "", width: "128", height: "128", loading: "lazy",
        decoding: "async" }));
  }
  const initial = (String(company || "").replace(/[^A-Za-z0-9]/g, "") || "?")[0].toUpperCase();
  const tile = el(doc, "span", { class: "logo-tile", "aria-hidden": "true" }, el(doc, "span", { text: initial }));
  tile.style.setProperty("--hue", String(hue(company)));
  return tile;
}

export async function loadKnownLogos(fetchImpl, url = "assets/logos/index.json") {
  try {
    const r = await fetchImpl(url, { credentials: "omit" });
    if (r.ok) setKnownLogos(await r.json());
  } catch { /* no list: every row shows its initial, which is still correct */ }
}
