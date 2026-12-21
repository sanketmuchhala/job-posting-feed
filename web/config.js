// Board configuration. API_BASE: where /api/jobs is served, as an https URL or a same-origin path
// (for example "/jobboard"). Configured APIs fail over to a labeled saved snapshot on outage.
// Leave it empty to use the labelled client-side fallback, which filters
// data/board/cs.json (and data/board/other.json when asked) in the browser (see assets/js/static-source.js).
export const API_BASE = "";
