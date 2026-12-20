"""Enrichment unit tests. Texts are written for the tests; shapes mirror the live ATS fields."""

import json

import pytest

from db import store
from ingest import backfill
from ingest.dedupe import dedupe
from ingest.enrich import ENRICH_VERSION, enrich
from ingest.enrich.location import parse_locations
from ingest.enrich.salary import from_structured, from_text
from ingest.enrich.visa import visa
from ingest.enrich.work_mode import work_mode
from ingest.normalize import normalize

T = "2027-01-02T12:00:00Z"


def four(s):
    return None if s is None else (s.min, s.max, s.currency, s.period)


# --- location -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("San Francisco, CA", ("San Francisco", "CA", "US", None)),
    ("New York, NY", ("New York", "NY", "US", None)),
    ("Washington, DC", ("Washington", "DC", "US", None)),
    ("Toronto, ON, Canada", ("Toronto", "ON", "CA", None)),
    ("London, UK", ("London", None, "GB", None)),
    ("Bengaluru, India", ("Bengaluru", None, "IN", None)),
    ("San Francisco, California, United States", ("San Francisco", "CA", "US", None)),
    ("United States", (None, None, "US", None)),
    ("Remote - US", (None, None, "US", "US")),
    ("Remote (US only)", (None, None, "US", "US")),
    ("US Remote", (None, None, "US", "US")),
    ("Remote, Canada", (None, None, "CA", "CA")),
    ("Remote - EMEA", (None, None, None, "EMEA")),
    ("Remote, Anywhere", (None, None, None, "global")),
    ("Remote", (None, None, None, "unspecified")),
    ("Hybrid - Seattle, WA", ("Seattle", "WA", "US", None)),
])
def test_parse_location(text, expected):
    p = parse_locations(text)[0]
    assert (p.city, p.region, p.country, p.remote_scope) == expected


def test_multi_location_keeps_every_place():
    places = parse_locations("Seattle, WA • New York, NY; Remote - US")
    assert [(p.city, p.region, p.remote) for p in places] == [
        ("Seattle", "WA", False), ("New York", "NY", False), (None, None, True)]


def test_structured_address_fills_gaps_only():
    s = {"address": {"addressLocality": "London", "addressRegion": "England", "addressCountry": "United Kingdom"}}
    p = parse_locations("London", s)[0]
    assert (p.city, p.region, p.country) == ("London", None, "GB")
    p = parse_locations("Remote", {"country": "US"})[0]
    assert (p.country, p.remote_scope) == ("US", "US")
    p = parse_locations("Austin, TX", {"country": "GB"})[0]
    assert p.country == "US"  # the text wins over a conflicting structured field


# --- work mode ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("structured, location, title, desc, mode", [
    ({"workplaceType": "OnSite"}, "Remote", "", "", "onsite"),  # structured wins
    ({"workplaceType": "hybrid"}, "", "", "", "hybrid"),
    ({"isRemote": True}, "", "", "", "remote"),
    ({}, "Remote - US", "", "", "remote"),
    ({}, "Hybrid - NYC", "", "", "hybrid"),
    ({}, "NYC", "Software Engineer (Remote)", "", "remote"),
    ({}, "NYC", "SWE", "This role is hybrid, 3 days in the office.", "hybrid"),
    ({}, "NYC", "SWE", "This position is fully remote.", "remote"),
    ({}, "NYC", "SWE", "You must work on-site full-time.", "onsite"),
    ({}, "NYC", "SWE", "We use remote collaboration tools and support remote teams.", "unknown"),
    ({}, "NYC", "SWE", "This position is not remote.", "unknown"),
    ({}, "NYC", "SWE", "The team was temporarily remote during 2020.", "unknown"),
    ({}, "San Francisco, CA", "SWE", "", "unknown"),
])
def test_work_mode(structured, location, title, desc, mode):
    assert work_mode(structured, location, title, desc)[0] == mode


# --- salary ---------------------------------------------------------------------------------------------------

def test_structured_salary_sources():
    ashby = {"compensation": {"summaryComponents": [
        {"compensationType": "EquityCashValue", "interval": "1 YEAR", "currencyCode": "GBP", "minValue": None},
        {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "GBP", "minValue": 92000,
         "maxValue": 126000}]}}
    lever = {"salaryRange": {"currency": "USD", "interval": "per-hour-wage", "min": 40, "max": 55}}
    gh = {"pay_input_ranges": [{"min_cents": 22280000, "max_cents": 29000000, "currency_type": "USD",
                                "title": "Annual Salary:"}]}
    assert four(from_structured(ashby)) == (92000, 126000, "GBP", "year")
    assert four(from_structured(lever)) == (40, 55, "USD", "hour")
    assert four(from_structured(gh)) == (222800, 290000, "USD", "year")
    assert from_structured({"salaryRange": {"currency": "USD", "interval": "per-year-salary", "min": 5,
                                            "max": 9}}) is None  # implausible annual pay
    assert from_structured({}) is None


@pytest.mark.parametrize("text, expected", [
    ("The base salary range for this role is $150,000 - $200,000 per year.", (150000, 200000, "USD", "year")),
    ("Salary: $120K–$160K", (120000, 160000, "USD", "year")),
    ("Pay range: $45/hr to $55/hr", (45, 55, "USD", "hour")),
    ("The annual base salary is £60,000 to £80,000.", (60000, 80000, "GBP", "year")),
    ("Compensation: €70.000 - €90.000", (70000, 90000, "EUR", "unknown")),
    ("The compensation range is CAD $170,000 - $204,000", (170000, 204000, "CAD", "year")),
    ("The monthly salary for this internship is $8,250 - $11,000.", (8250, 11000, "USD", "month")),
    ("CTC: 12-18 LPA", (1200000, 1800000, "INR", "year")),
    ("The US base salary range is $183,000 - $274,000 + bonus + equity.", (183000, 274000, "USD", "year")),
])
def test_salary_from_text(text, expected):
    assert four(from_text(text)) == expected


@pytest.mark.parametrize("text", [
    "We raised $100M in our Series C.",
    "This role is eligible for a $10,000 sign-on bonus.",
    "Equity of $50,000 - $100,000 annually.",
    "Fertility HRA (up to $10,000 per year).",
    "$1,000 learning stipend per year.",
    "Founded in 2015, we have 500 employees.",
    "Our platform processes $5 billion in transactions.",
    "Salary 2015-2020",
])
def test_salary_rejects_non_pay_amounts(text):
    assert from_text(text) is None


# --- visa -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, status", [
    ("We are unable to sponsor visas for this role.", "no"),
    ("Candidates must be authorized to work in the U.S. without sponsorship now or in the future.", "no"),
    ("This role requires U.S. citizenship due to export controls.", "no"),
    ("Visa sponsorship is available for this position.", "yes"),
    ("We may be able to sponsor for exceptional candidates.", "conditional"),
    ("We do sponsor visas! However, we aren't able to sponsor visas for every role and every candidate.",
     "conditional"),
    ("We sponsor H-1B visas. However, we are not able to sponsor for this specific role.", "no"),
    ("We sponsor visas. We also don't sponsor contractors.", "unknown"),  # conflicting
    ("F-1 OPT students are welcome to apply.", "unknown"),
    ("Applicants must have work authorization in Canada.", "unknown"),
    ("Offers may be conditioned on authorization under US export laws without sponsorship for a licence.",
     "unknown"),
    ("", "unknown"),
])
def test_visa(text, status):
    v = visa(text)
    assert v.status == status
    assert (v.evidence == ()) == (status == "unknown" and "sponsor visas." not in text)


# --- pipeline -------------------------------------------------------------------------------------------------

def test_enrich_output_contract():
    e = enrich("Senior Software Engineer", "Remote - US", "This role is fully remote. Salary: $150K–$190K.",
               {"workplaceType": "Remote"})
    assert e["work_mode"] == "remote" and e["remote_scope"] == "US"
    assert (e["salary_min"], e["salary_max"], e["salary_currency"], e["salary_source"]) == (
        150000, 190000, "USD", "description")
    assert e["enrich_version"] == ENRICH_VERSION
    assert e["locations"][0]["country"] == "US"


def _job(ext, title, location="Remote - US", description="", structured=None):
    return normalize({"external_id": ext, "title": title, "company": "Acme", "location": location,
                      "description": description, "apply_url": f"https://acme.example/jobs/{ext}",
                      "posted_at": "2026-12-01", "structured": structured or {}},
                     ats="lever", company_slug="acme", fetched_at=T)


def test_ingest_enriches_and_backfill_is_idempotent(db):
    jobs = [_job("1", "Data Scientist", "London, UK", "Salary: £60,000 - £80,000 per year.",
                 {"workplaceType": "hybrid", "country": "GB"}),
            _job("2", "Account Executive", "Seattle, WA • Remote - US")]
    store.upsert_groups(db, dedupe(jobs), T)
    rows = db.query("SELECT external_id, country, work_mode, salary_currency, enrich_version, source_meta FROM jobs "
                    "ORDER BY external_id")
    assert rows[0][:5] == ("1", "GB", "hybrid", "GBP", ENRICH_VERSION)
    assert json.loads(rows[0][5]) == {"country": "GB", "workplaceType": "hybrid"}
    assert db.query("SELECT COUNT(*) FROM job_locations")[0][0] == 3
    assert backfill.backfill_enrich(db)[0] == 0  # nothing stale
    db.execute("UPDATE jobs SET enrich_version = NULL")
    db.commit()
    assert backfill.backfill_enrich(db, dry_run=True)[0] == 2
    assert db.query("SELECT COUNT(*) FROM jobs WHERE enrich_version IS NULL")[0][0] == 2  # dry run wrote nothing
    assert backfill.backfill_enrich(db, batch=1)[:2] == (2, 2)
    assert db.query("SELECT COUNT(*) FROM job_locations")[0][0] == 3  # replaced, not duplicated
    assert backfill.backfill_enrich(db)[0] == 0


def test_structured_payload_is_bounded_and_untrusted():
    big = _job("9", "SWE", structured={"blob": "x" * 20000})
    assert big.structured == "{}"
    odd = _job("8", "SWE", structured=["not", "a", "dict"])
    assert odd.structured == "{}"


def test_sqlite_fts_tracks_inserts_and_updates(db):
    store.upsert_groups(db, dedupe([_job("1", "Machine Learning Engineer", description="PyTorch and CUDA")]), T)
    q = "SELECT j.title FROM jobs_fts f JOIN jobs j ON j.rowid = f.rowid WHERE jobs_fts MATCH ?"
    assert db.query(q, ('"pytorch"',)) == [("Machine Learning Engineer",)]
    store.upsert_groups(db, dedupe([_job("1", "Machine Learning Engineer", description="JAX only")]), T)
    assert db.query(q, ('"pytorch"',)) == []
    assert db.query(q, ('"jax"',)) == [("Machine Learning Engineer",)]


def test_backfill_cli(tmp_path, capsys):
    url = f"sqlite:///{tmp_path / 'j.db'}"
    d = store.connect(url)
    store.upsert_groups(d, dedupe([_job("1", "Data Scientist")]), T)
    d.close()
    assert backfill.main(["--database-url", url, "--dry-run"]) == 0
    assert "would process 0" in capsys.readouterr().out
    assert backfill.main(["--database-url", url, "--rebuild-fts"]) == 0
    assert "rebuilt jobs_fts" in capsys.readouterr().out


def test_city_spellings_are_canonical_but_otherwise_kept():
    from ingest.enrich.location import canonical_city

    assert canonical_city("New York City") == "New York"
    assert canonical_city("NYC") == "New York"
    assert canonical_city("Bangalore") == "Bengaluru"
    assert canonical_city("new  york") == "New York"
    assert canonical_city("McLean") == "McLean"
    assert canonical_city("New York Metropolitan Area") == "New York Metropolitan Area"
    assert canonical_city(None) is None


def test_salary_with_currency_code_after_amounts():
    from ingest.enrich.salary import from_text

    s = from_text("The expected base salary ranges for this position are:\n"
                  "187,500 USD – 364,000 USD for Level 4; and 232,500 USD – 442,000 USD for Level 5.")
    assert (s.min, s.max, s.currency, s.period) == (187500, 364000, "USD", "year")
    s = from_text("The expected hourly rate for this position is 20 USD – 94 USD.")
    assert (s.min, s.max, s.currency, s.period) == (20, 94, "USD", "hour")
    assert from_text("We raised 20 USD – 40 USD in funding.") is None
    assert from_text("Revenue of 3,000 USD - 5,000 USD per customer.") is None
