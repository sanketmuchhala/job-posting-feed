// Decode data/board/{cs,other}.json (format "board-1", written by ingest/board_split.py) back to exactly the
// data/jobs.json shape ({...meta, columns, jobs}) for its rows, so static-source.js reads either the same way.
// ingest/board_split.py:decode is the reference implementation; tests check both against one fixture.

export const FORMAT = "board-1";

function slugify(text, limit) {  // ingest.seo.slugify
  const s = String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return s.slice(0, limit).replace(/-+$/, "") || "role";
}

export function decodeBoard(doc) {
  if (!doc || doc.format !== FORMAT) throw new Error(`unknown board data format ${doc && doc.format}`);
  const { columns, packed, companies, dict, rows } = doc;
  const kinds = packed.map((c) => (c in dict ? 1 : c === "url" ? 2 : c === "page" ? 3 : 0));
  const jobs = new Array(rows.length);
  const vals = {};
  for (let n = 0; n < rows.length; n++) {
    const r = rows[n];
    const [name, slug, prefix] = companies[r[0]];
    vals.company = name;
    vals.company_slug = slug;
    for (let i = 0; i < packed.length; i++) {
      const c = packed[i];
      let v = r[i + 1];
      const k = kinds[i];
      if (k === 1) v = v == null ? null : dict[c][v];
      else if (k === 2) v = prefix + v;
      else if (k === 3 && typeof v === "string" && v[0] === "#") {
        v = `/jobs/${slugify(slug, 80)}/${slugify(vals.title, 60)}-${v.slice(1)}/`;
      }
      vals[c] = v;
    }
    jobs[n] = columns.map((c) => vals[c]);
  }
  const meta = {};
  for (const [k, v] of Object.entries(doc)) {
    if (!["format", "columns", "packed", "companies", "dict", "rows"].includes(k)) meta[k] = v;
  }
  return { ...meta, columns, jobs };
}
