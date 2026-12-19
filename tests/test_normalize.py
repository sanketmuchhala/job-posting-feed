from datetime import UTC, datetime

from job_feed.normalize import canonical_url, jobright_id, listing_id, parse_date, split_locations, sponsorship

JAN2 = datetime(2027, 1, 2, 9, 0, tzinfo=UTC)


# ----- identity -----

def test_jobright_id_from_listing_url():
    url = "https://jobright.ai/jobs/info/6B26689E14DF4CB6E63C91A1?utm_campaign=SWE&utm_source=1103"
    assert jobright_id(url) == "6b26689e14df4cb6e63c91a1"
    assert listing_id(url, "Acme", "Engineer", "Austin")[:2] == ("jr:6b26689e14df4cb6e63c91a1", "jobright")


def test_tracking_params_stripped_job_params_kept():
    url = "HTTPS://Boards.Example.com/acme/jobs/?gh_jid=123&utm_source=x&utm_medium=y&ref=feed&gh_src=a&jobId=9#apply"
    assert canonical_url(url) == "https://boards.example.com/acme/jobs?gh_jid=123&jobId=9"
    for p in ("fbclid=1", "gclid=2", "trk=3", "source=4"):
        assert canonical_url(f"https://x.example/j?id=5&{p}") == "https://x.example/j?id=5"
    assert canonical_url("https://x.example/j?req=R1&jid=7") == "https://x.example/j?jid=7&req=R1"


def test_same_posting_with_different_tracking_gets_one_id():
    a = listing_id("https://x.example/jobs/1?utm_source=a", "A", "T", "L")[0]
    b = listing_id("https://x.example/jobs/1?utm_source=b&ref=z", "A", "T", "L")[0]
    assert a == b and a.startswith("url:")


def test_different_job_params_stay_separate():
    a = listing_id("https://x.example/jobs?gh_jid=1", "A", "T", "Austin")[0]
    b = listing_id("https://x.example/jobs?gh_jid=2", "A", "T", "Denver")[0]
    assert a != b


def test_fallback_id_from_company_title_location():
    a = listing_id(None, "Acme  Inc", "Data Analyst", "Austin, TX")
    b = listing_id("apply", "acme inc", "data analyst", "austin tx")
    assert a[1] == "company_title_location" and a[0] == b[0]
    assert a[0] != listing_id(None, "Acme Inc", "Data Analyst", "Denver, CO")[0]


# ----- dates -----

def test_month_day_without_year_resolves_to_previous_year():
    assert parse_date("Dec 29", JAN2) == ("2026-12-29", "month_day_inferred", True)
    assert parse_date("Jan 2", JAN2) == ("2027-01-02", "month_day_inferred", True)
    assert parse_date("December 31", JAN2) == ("2026-12-31", "month_day_inferred", True)


def test_year_never_comes_from_a_repo_name():
    # The reference is the README commit time, not "2026" from a repo called 2026-Internship.
    ref = datetime(2028, 3, 1, tzinfo=UTC)
    assert parse_date("Feb 10", ref)[0] == "2028-02-10"


def test_exact_dates_and_unknowns():
    assert parse_date("2026-05-06", JAN2) == ("2026-05-06", "day", False)
    assert parse_date("Mar 4, 2025", JAN2) == ("2025-03-04", "day", False)
    assert parse_date("", JAN2) == (None, "unknown", False)
    assert parse_date("unknown", JAN2) == (None, "unknown", False)
    assert parse_date("soon", JAN2) == (None, "unknown", False)
    assert parse_date("Feb 30", JAN2) == (None, "unknown", False)


def test_feb_29_skips_non_leap_years():
    assert parse_date("Feb 29", datetime(2029, 3, 1, tzinfo=UTC))[0] == "2028-02-29"


# ----- sponsorship -----

def test_sponsorship_explicit_vs_historical_vs_unknown():
    assert sponsorship("🏅") == "explicit"
    assert sponsorship("🥈") == "historical"  # "sponsored this category in the past three years"
    assert sponsorship("") == "historical"  # in the H1B table: sponsored before, not promised now
    assert sponsorship(None) == "unknown"  # table with no sponsorship column
    assert sponsorship("No sponsorship") == "none_reported"
    assert sponsorship("❓") == "unknown"


def test_split_locations():
    assert split_locations("Austin, TX; Denver, CO") == ["Austin, TX", "Denver, CO"]
    assert split_locations("Liberty Lake, WA, United States") == ["Liberty Lake, WA, United States"]
    assert split_locations("unknown") == []
