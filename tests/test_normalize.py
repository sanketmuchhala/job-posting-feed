import pytest

from ingest.normalize import (
    RecordRejected,
    html_to_text,
    iso_utc,
    norm_company,
    norm_location,
    norm_title,
    normalize,
    work_model,
)

FETCHED = "2027-01-02T12:00:00Z"


def raw(**kw):
    base = {"external_id": "1", "title": " Software  Engineer ", "company": "Acme, Inc.", "location": "Austin, TX",
            "description": "x", "apply_url": "https://acme.example/jobs/1?utm_medium=api", "posted_at": "2026-12-01"}
    return base | kw


def test_normalize_builds_the_common_schema():
    job = normalize(raw(), ats="greenhouse", company_slug="acme", fetched_at=FETCHED)
    assert (job.external_id, job.ats, job.company_slug, job.title, job.company) == \
        ("1", "greenhouse", "acme", "Software Engineer", "Acme, Inc.")
    assert job.apply_url == "https://acme.example/jobs/1" and job.apply_url_kind == "employer"
    assert job.posted_at == "2026-12-01T00:00:00Z" and job.fetched_at == FETCHED
    assert job.keys == ("software engineer", "acme", "austin tx")


@pytest.mark.parametrize("bad", [
    {"apply_url": "https://jobright.ai/jobs/info/abc"}, {"apply_url": None}, {"title": ""}, {"external_id": ""},
    {"apply_url": "https://tinyurl.com/x"},
])
def test_normalize_rejects(bad):
    with pytest.raises(RecordRejected):
        normalize(raw(**bad), ats="greenhouse", company_slug="acme", fetched_at=FETCHED)


def test_dates():
    assert iso_utc(1764597600000) == "2025-12-01T14:00:00Z"
    assert iso_utc("2026-12-10T10:00:00-05:00") == "2026-12-10T15:00:00Z"
    assert iso_utc("not a date") is None and iso_utc(None) is None


def test_text_keys():
    assert norm_title("Sr. Software Eng (R12345)") == "senior software engineer"
    assert norm_title("Data Analyst - Req #44120") == "data analyst"
    assert norm_company("Acme Corporation") == norm_company("ACME, Inc.") == "acme"
    assert norm_location("San Francisco, CA • New York, NY") == "san francisco ca"
    assert norm_location("Austin, TX, United States") == "austin tx"


def test_html_and_work_model():
    assert html_to_text("&lt;p&gt;Build &amp;amp; ship&lt;/p&gt;&lt;li&gt;Python&lt;/li&gt;") == "Build & ship\nPython"
    assert work_model("on-site") == "On Site" and work_model("Hybrid") == "Hybrid"
    assert work_model("", "Remote - US") == "Remote" and work_model(None, "Austin, TX") == ""
