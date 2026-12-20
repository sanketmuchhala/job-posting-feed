import pytest

from ingest.url_validator import UrlRejected, classify_url, clean_url, is_direct


@pytest.mark.parametrize("url", [
    "https://jobright.ai/jobs/info/6b26fd1d14df4cb6e63ca297",        # planted aggregator
    "https://www.adzuna.co.uk/jobs/land/ad/129698749?v=712F",       # aggregator redirect
    "https://www.indeed.com/viewjob?jk=abc",
    "https://www.linkedin.com/jobs/view/123",
    "https://remotive.com/remote-jobs/software-dev/x-123",
    "https://remoteok.com/remote-jobs/123",
    "https://www.arbeitnow.com/jobs/companies/x/y",
    "https://bit.ly/3abc",                                           # shortener
    "https://lnkd.in/xyz",
    "https://click.appcast.io/track/abc",                            # click tracker
    "https://app.careerpuck.com/job-board/lyft/job/1",               # third-party careers host
    "http://acme.example/careers/1",                                 # not https
    "https://user:pw@acme.example/careers",                          # credentials
    "https://192.168.1.10/careers",                                  # IP host
    "https://boards-api.greenhouse.io/v1/boards/acme/jobs/1",        # API, not a job page
    "https://jobs.lever.co/",                                        # ATS without a board
    "",
])
def test_gate_rejects(url):
    with pytest.raises(UrlRejected):
        classify_url(url)


def test_ats_page_must_belong_to_the_company():
    assert classify_url("https://jobs.lever.co/acme/aa-11", "acme") == "ats"
    with pytest.raises(UrlRejected, match="belongs to"):
        classify_url("https://jobs.lever.co/othercorp/aa-12", "acme")
    assert classify_url("https://jobs.smartrecruiters.com/AcmeCo/7001-x", "acmeco") == "ats"


@pytest.mark.parametrize("url, kind", [
    ("https://stripe.com/jobs/search?gh_jid=8138044", "employer"),
    ("https://careers.airbnb.com/positions/8485054?gh_jid=8485054", "employer"),
    ("https://boards.greenhouse.io/figma/jobs/6280374004", "ats"),
    ("https://job-boards.greenhouse.io/reddit/jobs/8404171", "ats"),
    ("https://jobs.ashbyhq.com/ramp/a6f9", "ats"),
])
def test_gate_accepts_employer_pages(url, kind):
    assert classify_url(url) == kind and is_direct(url)


def test_clean_url_strips_tracking_but_keeps_job_ids():
    assert clean_url("https://Acme.example/careers/1?gh_jid=1&gh_src=x&utm_source=y&ref=z#top") == \
        "https://acme.example/careers/1?gh_jid=1"
