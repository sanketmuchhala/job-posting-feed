from ingest.config import DEFAULT_PATH, load_companies
from ingest.sources import SOURCES


def test_example_config_uses_only_enabled_sources():
    companies = load_companies(DEFAULT_PATH)
    # workday: owner-approved 2026-12-20
    assert 40 <= len(companies) <= 100 and {c.ats for c in companies} == {"greenhouse", "lever", "ashby", "workday"}
    assert {c.ats for c in companies} <= {name for name, s in SOURCES.items() if s.enabled}
    assert len({(c.ats, c.slug) for c in companies}) == len(companies)


def test_disabled_sources_are_the_ones_that_link_to_their_own_sites():
    assert {n for n, s in SOURCES.items() if not s.enabled} == {"arbeitnow", "remotive", "remoteok", "smartrecruiters"}
