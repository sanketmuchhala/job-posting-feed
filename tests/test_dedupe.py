from ingest.dedupe import dedupe, title_similarity
from ingest.normalize import normalize

FETCHED = "2027-01-02T12:00:00Z"


def job(ats, ext, title, url, company="Acme", location="San Francisco, CA", description="", slug="acme",
        fetched=FETCHED):
    return normalize({"external_id": ext, "title": title, "company": company, "location": location,
                      "description": description, "apply_url": url, "posted_at": "2026-12-01"},
                     ats=ats, company_slug=slug, fetched_at=fetched)


def test_exact_duplicate_keeps_latest_fetch():
    old = job("greenhouse", "1", "Software Engineer", "https://acme.example/jobs/1", fetched="2027-01-01T00:00:00Z")
    new = job("greenhouse", "1", "Software Engineer II", "https://acme.example/jobs/1")
    groups = dedupe([old, new])
    assert len(groups) == 1 and groups[0].primary.title == "Software Engineer II"


def test_cross_ats_fuzzy_match_prefers_employer_domain():
    lever = job("lever", "aa", "Software Engineer - New Grad", "https://jobs.lever.co/acme/aa", description="x")
    gh = job("greenhouse", "1", "Software Engineer, New Grad", "https://acme.example/careers/1",
             location="San Francisco, CA, United States")
    groups = dedupe([lever, gh])
    assert len(groups) == 1
    assert groups[0].primary.apply_url == "https://acme.example/careers/1"
    assert {m.ats for m in groups[0].members} == {"lever", "greenhouse"}


def test_same_ats_similar_titles_stay_separate():
    a = job("greenhouse", "1", "Software Engineer", "https://acme.example/jobs/1")
    b = job("greenhouse", "2", "Software Engineer", "https://acme.example/jobs/2")
    assert len(dedupe([a, b])) == 2


def test_different_company_location_or_title_are_different_jobs():
    base = job("lever", "aa", "Software Engineer", "https://jobs.lever.co/acme/aa")
    other_city = job("greenhouse", "1", "Software Engineer", "https://acme.example/1", location="Austin, TX")
    other_co = job("greenhouse", "2", "Software Engineer", "https://globex.example/2", company="Globex", slug="globex")
    other_title = job("greenhouse", "3", "Product Manager", "https://acme.example/3")
    assert len(dedupe([base, other_city, other_co, other_title])) == 4


def test_title_similarity_ignores_word_order():
    assert title_similarity("engineer software senior", "senior software engineer") == 1.0
