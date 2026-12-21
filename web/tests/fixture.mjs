// Synthetic jobs written for these tests (not real listings), in the exported jobs.json format.
export const NOW = new Date("2027-01-10T12:00:00Z");
const day = (n) => new Date(NOW.getTime() - n * 86400000).toISOString().slice(0, 10);

const COLUMNS = ["id", "title", "company", "location", "work_model", "posted", "url", "tracks", "first_seen", "role",
  "ats", "category", "subcategory", "seniority", "work_mode", "countries", "remote_scope", "salary_min", "salary_max",
  "salary_currency", "salary_period", "visa", "classification", "company_slug", "cities"];

// id, title, company, slug, days ago, category, subcategory, seniority, work mode, countries, salary, visa, status, url
const ROWS = [
  ["j1", "Machine Learning Engineer", "Acme", "acme", 2, "ai", "machine-learning-engineer", "mid", "remote", ["US"], [180000, 220000, "USD", "year"], "yes", "classified"],
  ["j2", "Senior Applied AI Engineer", "Acme", "acme", 5, "ai", "applied-ai-engineer", "senior", "remote", ["GB"], null, "unknown", "classified"],
  ["j3", "AI Research Scientist", "Globex", "globex", 3, "ai", "research-scientist", "unknown", "onsite", ["US"], null, "unknown", "classified"],
  ["j4", "Machine Learning Engineer, Ranking", "Globex", "globex", 20, "ai", "machine-learning-engineer", "mid", "remote", ["US"], null, "unknown", "classified"],
  ["j5", "Backend Engineer", "Initech", "initech", 1, "software-engineering", "backend-engineer", "mid", "remote", ["US"], [150000, 170000, "USD", "year"], "no", "classified"],
  ["j6", "Data Scientist", "Initech", "initech", 4, "data", "data-scientist", "mid", "hybrid", ["US"], null, "conditional", "classified"],
  ["j7", "Account Executive", "Acme", "acme", 1, null, null, "unknown", "remote", ["US"], null, "unknown", "non_cs"],
  ["j8", "Inference Engineer", "Globex", "globex", 6, "ai", "ml-infrastructure-engineer", "mid", "hybrid", ["GB", "US"], [120000, 150000, "GBP", "year"], "unknown", "classified"],
  ["j9", "Chief of Staff", "Initech", "initech", 2, null, null, "unknown", "remote", ["US"], null, "unknown", "uncategorized"],
  ["j10", "Frontend Engineer <img src=x onerror=alert(1)>", "Evil & Co", "evilco", 1, "software-engineering", "frontend-engineer", "entry", "onsite", ["DE"], null, "unknown", "classified"],
];

const CITIES = { j3: ["San Francisco"], j5: ["New York"], j6: ["New York"], j8: ["London", "New York"] };

export function makeData({ url } = {}) {
  return {
    schema: "jobboard/direct-v1",
    generated_at: NOW.toISOString(),
    columns: COLUMNS,
    roles: [["software", "Software"]],
    hidden_by_default: [],
    taxonomy: {
      version: "1.0",
      categories: [["ai", "AI & Machine Learning"], ["software-engineering", "Software Engineering"], ["data", "Data"]],
      subcategories: [["machine-learning-engineer", "Machine Learning Engineer", "ai"],
        ["applied-ai-engineer", "Applied AI Engineer", "ai"], ["research-scientist", "Research Scientist", "ai"],
        ["ml-infrastructure-engineer", "ML Infrastructure Engineer", "ai"],
        ["backend-engineer", "Backend Engineer", "software-engineering"],
        ["frontend-engineer", "Frontend Engineer", "software-engineering"], ["data-scientist", "Data Scientist", "data"]],
    },
    jobs: ROWS.map(([id, title, company, slug, d, cat, sub, level, mode, countries, sal, visa, status]) => [
      id, title, company, countries.join("; "), mode, day(d),
      url && url[id] !== undefined ? url[id] : `https://jobs.lever.co/${slug}/${id}`, 4,
      `${day(d)}T00:00:00Z`, 0, "lever", cat, sub, level, mode, countries, null,
      sal ? sal[0] : null, sal ? sal[1] : null, sal ? sal[2] : null, sal ? sal[3] : null, visa, status, slug,
      CITIES[id] || []]),
    counts: { open: ROWS.length, companies: 4 },
  };
}

// data/board/{cs,other}.json for makeData(): the simplest valid "board-1" packing (no URL prefixes, no
// dictionaries, pages as is), so tests can serve the homepage's real file format.
export function packBoard(data, part) {
  const at = Object.fromEntries(data.columns.map((c, i) => [c, i]));
  const rows = data.jobs.filter((r) => (r[at.classification] === "classified") === (part === "cs"));
  const companies = [];
  const index = new Map();
  const packed = data.columns.filter((c) => c !== "company" && c !== "company_slug");
  const { jobs, columns, ...meta } = data;
  return { format: "board-1", ...meta, columns, packed, dict: {}, companies,
    rows: rows.map((r) => {
      const key = `${r[at.company]}\u0000${r[at.company_slug]}`;
      if (!index.has(key)) { index.set(key, companies.length); companies.push([r[at.company], r[at.company_slug], ""]); }
      return [index.get(key), ...packed.map((c) => r[at[c]])];
    }) };
}
