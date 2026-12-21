"""Crawlable HTML pages (ingest/seo.py): one page per role with JobPosting JSON-LD, landing pages, sitemap."""

import json
import re
import xml.etree.ElementTree as ET
from datetime import timedelta

import pytest

from ingest import lineage, seo
from ingest.export import export
from tests.conftest import NOW
from tests.fakes import FakeWeb, ats_routes
from tests.test_ingest import run

LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


@pytest.fixture
def site(db, tmp_path):
    run(db, FakeWeb(ats_routes()))
    lineage.run(db, NOW)
    export(db, tmp_path, now=NOW + timedelta(hours=1))
    return tmp_path


def _recs(site):
    return json.loads((site / "v1/jobs.json").read_text())["jobs"]


def _ld(text):
    return [json.loads(x) for x in LD.findall(text)]


def test_every_role_has_a_page_with_a_direct_apply_link(site):
    recs = _recs(site)
    assert recs
    for r in recs:
        text = (site / seo.job_path(r).lstrip("/") / "index.html").read_text()
        assert f'href="{seo.esc(r["apply_url"])}"' in text
        assert f'<link rel="canonical" href="https://jobsboard.dev{seo.job_path(r)}">' in text


def test_job_posting_json_ld_has_googles_required_fields(site):
    seen = 0
    for r in _recs(site):
        docs = _ld((site / seo.job_path(r).lstrip("/") / "index.html").read_text())
        assert any(d["@type"] == "BreadcrumbList" for d in docs)
        for d in docs:
            if d["@type"] != "JobPosting":
                continue
            seen += 1
            for key in ("title", "description", "datePosted", "hiringOrganization"):
                assert d[key], key
            assert "jobLocation" in d or d.get("jobLocationType") == "TELECOMMUTE"
            assert d["directApply"] is False
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["datePosted"])
    assert seen


def test_job_posting_is_left_out_without_a_location():
    rec = {"work_model": None, "country": None, "title": "Engineer"}
    assert seo.job_posting(rec, {}, "<p>x</p>") is None


def test_job_posting_never_guesses_employment_type_or_expiry():
    rec = {"work_model": "remote", "country": "US", "title": "Engineer", "company": "Acme", "canonical_id": "a:b:c",
           "company_slug": "acme", "seniority": "senior", "compensation": None,
           "liveness": {"first_seen_at": "2026-01-02T00:00:00Z"}}
    doc = seo.job_posting(rec, {}, "<p>x</p>")
    assert doc["jobLocationType"] == "TELECOMMUTE"
    assert doc["applicantLocationRequirements"]["name"] == "United States"
    assert "employmentType" not in doc and "validThrough" not in doc and "baseSalary" not in doc


def test_landing_pages_and_hubs_exist(site):
    recs = _recs(site)
    assert (site / "jobs/index.html").is_file() and (site / "roles/index.html").is_file()
    for key in {seo.company_key(r) for r in recs}:
        assert (site / "jobs" / key / "index.html").is_file()
    for slug, (_, _, keep) in seo.facets(recs).items():
        written = (site / "roles" / slug / "index.html").is_file()
        assert written == (sum(1 for r in recs if keep(r)) >= seo.MIN_FACET), slug


def test_sitemap_lists_every_generated_page(site):
    root = ET.fromstring((site / "sitemap.xml").read_text())
    locs = {e.text for e in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
    for r in _recs(site):
        assert "https://jobsboard.dev" + seo.job_path(r) in locs
    assert {"https://jobsboard.dev/jobs/", "https://jobsboard.dev/roles/"} <= locs
    assert len(locs) == len(root)  # no duplicates


def test_home_page_links_to_the_landing_pages(site):
    text = (site / "index.html").read_text()
    assert seo.BROWSE_MARKER not in text
    footer = text[text.index("<footer"):text.index("</footer>")]
    assert '<a href="/roles/">Browse by role</a>' in footer and '<a href="/jobs/">By employer</a>' in footer
    popular = footer[footer.index("footer-popular"):]
    assert popular.count("<li>") <= seo.POPULAR_LIMIT


def test_popular_footer_column_skips_fixed_links_and_is_capped():
    browse = [("/roles/", "Browse all"), ("/jobs/", "By employer")]
    browse += [(f"/roles/c{i}/", f"C{i} jobs") for i in range(20)]
    html = seo.browse_links(browse)
    assert html.count("<li>") == seo.POPULAR_LIMIT and 'href="/roles/"' not in html and 'href="/roles/c0/"' in html


def test_404_page_is_not_indexed(site):
    assert '<meta name="robots" content="noindex">' in (site / "404.html").read_text()


def test_no_accusatory_labels_in_any_page(site):
    for f in site.rglob("*.html"):
        text = f.read_text().lower()
        for word in ("fake job", "ghost job", "scam"):
            assert word not in text, f


def test_text_is_escaped_and_json_ld_cannot_close_its_script():
    rec = {"canonical_id": "x:acme:1", "company": "Acme <b>", "company_slug": "acme", "title": "</script><b>x",
           "location": "Remote", "country": "US", "work_model": "remote", "seniority": None, "category": "backend",
           "compensation": None, "visa_sponsorship": None, "stack_tags": [], "apply_url": "https://a.example/?q=\"x",
           "liveness": {"first_seen_at": "2026-01-02T00:00:00Z", "last_verified_at": "2026-01-03T00:00:00Z",
                        "days_open": 1, "repost_count_90d": 0}}
    text = seo.job_page(rec, {}, "Hello <i>\n\n- one\n\n- two", [rec])
    markup = LD.sub("", text)  # inside JSON-LD the text is JSON, not markup
    assert "<b>" not in markup and "<i>" not in markup
    assert text.count("</script>") == text.count("<script")
    assert 'href="https://a.example/?q=&quot;x"' in text
    assert all(_ld(text))


def test_markdown_bullets_and_paragraphs():
    assert seo.md_to_html("Intro text.\n\n- a\n\n- b\n\nOutro text.") == (
        "<p>Intro text.</p>\n<ul><li>a</li><li>b</li></ul>\n<p>Outro text.</p>")


def test_slugify():
    assert seo.slugify("Sr. Backend Engineer (Go/Rust) — NYC") == "sr-backend-engineer-go-rust-nyc"
    assert seo.slugify("!!!") == "role"


def test_board_data_links_each_role_to_its_page(site):
    data = json.loads((site / "data/jobs.json").read_text())
    at = data["columns"].index("page")
    assert data["columns"][-1] == "page"  # appended: older readers keep their column positions
    pages = [row[at] for row in data["jobs"] if row[at]]
    assert len(pages) == len(_recs(site))  # every role in the open-data scope has a page, and the board knows it
    for path in pages:
        assert re.fullmatch(r"/jobs/[a-z0-9-]+/[a-z0-9-]+/", path)
        assert (site / path.lstrip("/") / "index.html").is_file()


def test_logos_are_served_from_this_site_and_never_break(tmp_path, monkeypatch):
    monkeypatch.setattr(seo, "LOGOS", tmp_path)
    seo.logo_path.cache_clear()
    (tmp_path / "acme.png").write_bytes(b"png")
    assert seo.logo_path("acme") == "/assets/logos/acme.png"
    assert seo.logo_path("globex") == ""
    tile = seo.logo_tile("Acme", seo.logo_path("acme"))
    assert 'src="/assets/logos/acme.png"' in tile and "has-logo" in tile
    assert "http" not in tile and "onerror" not in tile  # no third-party request, no script
    seo.logo_path.cache_clear()


def test_logo_tile_falls_back_to_an_initial():
    tile = seo.logo_tile("<Acme>", "")
    assert "<img" not in tile and ">A<" in tile and "<Acme>" not in tile


def test_committed_logos_are_normalised_pngs():
    from PIL import Image
    files = list(seo.LOGOS.glob("*.png"))
    assert files
    for f in files:
        with Image.open(f) as im:
            assert im.format == "PNG" and im.size == (128, 128), f.name


def test_section_titles_in_descriptions_become_headings():
    out = seo.md_to_html("About the team\n\nWe build things.\n\nWhat you'll do:\n\n- Ship")
    assert out.startswith("<h3>About the team</h3>") and "<h3>What you&#x27;ll do</h3>" in out
    assert "<p>We build things.</p>" in out


def test_logo_index_matches_the_logo_files():
    index = json.loads((seo.LOGOS / "index.json").read_text())
    assert index == sorted(f.stem for f in seo.LOGOS.glob("*.png"))


def test_every_list_row_starts_with_a_logo_tile(site):
    for rel in ("jobs/index.html", "roles/remote/index.html"):
        f = site / rel
        if f.is_file():
            rows = re.findall(r'<li class="seo-row">(.{0,40})', f.read_text())
            assert rows and all(r.startswith('<span class="logo-tile') for r in rows), rel


def test_the_crawler_user_agent_contact_page_is_in_the_build(site):
    """ingest/http.py's User-Agent advertises a contact URL: it must be a real page of the built site."""
    import re
    from urllib.parse import urlsplit

    from ingest.http import USER_AGENT
    url = re.search(r"\+(https://[^;)\s]+)", USER_AGENT).group(1)
    parts = urlsplit(url)
    assert parts.netloc == "jobsboard.dev"
    page = site / parts.path.strip("/") / "index.html"  # GitHub Pages serves /about from about/index.html
    text = page.read_text()
    assert "JobsBoardDev/1.0" in text and "robots.txt" in text and "github.com/sanketmuchhala/jobboard/issues" in text
    assert "https://jobsboard.dev/about/" in (site / "sitemap.xml").read_text()


def test_board_split_files_decode_to_the_board_export(site):
    """The homepage loads data/board/{cs,other}.json; together they are exactly data/jobs.json's rows."""
    from ingest import board_split
    data = json.loads((site / "data/jobs.json").read_text())
    cs = board_split.decode(json.loads((site / "data/board/cs.json").read_text()))
    other = board_split.decode(json.loads((site / "data/board/other.json").read_text()))
    at = data["columns"].index("classification")
    assert cs["jobs"] == [r for r in data["jobs"] if r[at] == "classified"] and cs["jobs"]
    assert other["jobs"] == [r for r in data["jobs"] if r[at] != "classified"]
    assert 'createBoardSource(fetchImpl)' in (site / "assets/js/api.js").read_text()
