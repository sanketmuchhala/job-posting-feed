from job_feed.parsers.markdown_tables import parse_readme, split_row
from tests.conftest import fixture


def rows_by_title(result):
    return {r.title: r for r in result.rows}


# ----- category_5col -----

def test_category_rows_links_bold_and_entities():
    res = parse_readme(fixture("category.md"))
    assert res.parser_kind == "category_5col"
    assert res.malformed_row_count == 0
    rows = rows_by_title(res)
    first = rows["Widget Engineer"]
    assert first.company == "Acme Widgets"  # **[..](..)** unwrapped
    assert first.company_url == "https://acme.example"
    assert first.title_url.startswith("https://jobright.ai/jobs/info/aaaa0000aaaa0000aaaa0001")
    assert first.work_model == "Hybrid"
    assert first.date_raw == "Dec 29"
    assert rows["Fastener Analyst"].company == "Bolt & Nut Co"  # &amp;
    assert rows["Fastener Analyst"].location == "Denver, CO"  # &nbsp;


def test_continuation_row_carries_company_forward():
    rows = rows_by_title(parse_readme(fixture("category.md")))
    assert rows["Senior Widget Engineer"].company == "Acme Widgets"
    assert rows["Senior Widget Engineer"].company_url == "https://acme.example"


def test_company_resets_at_every_table_boundary():
    rows = rows_by_title(parse_readme(fixture("category.md")))
    # First row of the second table is a ↳ with nothing above it in *that* table.
    assert rows["Orphan Role"].company == "unknown"


def test_reordered_columns_and_italic_company():
    rows = rows_by_title(parse_readme(fixture("category.md")))
    r = rows["Reordered Role"]
    assert (r.company, r.location, r.work_model, r.date_raw) == ("Delta Labs", "Salem, OR", "Hybrid", "2026-12-20")


def test_multiple_tables_and_html_table():
    res = parse_readme(fixture("category.md"))
    assert res.job_tables == 3
    rows = rows_by_title(res)
    echo = rows["Echo Analyst"]
    assert echo.company == "Echo & Sons"
    assert echo.title_url == "https://jobright.ai/jobs/info/aaaa0000aaaa0000aaaa0008"
    assert echo.locations == ["Tulsa, OK", "Wichita, KS"]  # <br> separated cities
    lead = rows["Echo Lead"]
    assert lead.company == "Echo & Sons"  # empty cell carries forward inside the html table
    assert lead.work_model == "unknown" and lead.date_raw == "unknown"  # empty optional cells


def test_pipes_inside_link_text_and_escaped_pipes_stay_in_the_cell():
    rows = rows_by_title(parse_readme(fixture("category.md")))
    assert rows["Gizmo Tester"].company == "Gizmo Corp | Makers of Things"
    assert rows["Pipe Fitter"].company == "Link Pipe Inc | Tagline Here"
    assert rows["Pipe Fitter"].location == "Provo, UT"
    assert rows["Cog Designer"].date_raw == "Dec 31"  # stray trailing pipe ignored


def test_split_row_honours_escapes():
    assert split_row(r"| a \| b | c |") == ["a | b", "c"]


# ----- h1b_7col -----

def test_h1b_unescaped_pipe_in_location_keeps_date_posted():
    res = parse_readme(fixture("h1b.md"))
    assert res.parser_kind == "h1b_7col"
    assert res.malformed_row_count == 0
    assert res.repaired_row_count == 2
    rows = rows_by_title(res)
    ds = rows["Data Scientist"]
    assert ds.date_raw == "2026-05-06"  # not truncated by the extra cell
    assert ds.locations == ["San Francisco, CA", "New York City, NY"]
    assert ds.sponsorship_raw == "🏅"
    assert ds.link_url.startswith("https://jobright.ai/jobs/info/bbbb0000bbbb0000bbbb0001")
    three = rows["Analyst"]
    assert three.locations == ["Boston, MA", "Chicago, IL", "Austin, TX"]
    assert three.date_raw == "2026-05-04" and three.level == "Entry"


def test_h1b_escaped_pipe_in_title_and_blank_badge():
    rows = rows_by_title(parse_readme(fixture("h1b.md")))
    ml = rows["ML Engineer | Platform"]
    assert ml.company == "Foxtrot AI"
    assert ml.sponsorship_raw == ""  # blank cell, kept as blank (historical), not None
    assert ml.level == "Mid-Level"


def test_h1b_plain_apply_text_without_url_is_still_a_row():
    rows = rows_by_title(parse_readme(fixture("h1b.md")))
    assert rows["Backend Engineer"].posting_url is None


# ----- malformed / unsupported -----

def test_malformed_rows_are_counted_with_samples_not_raised():
    res = parse_readme(fixture("malformed.md"))
    assert len(res.rows) == 1
    assert res.malformed_row_count == 2
    reasons = [s.reason for s in res.malformed_samples]
    assert any("missing both job title and URL" in r for r in reasons)
    assert any("could not re-anchor" in r for r in reasons)
    assert all(len(s.text) <= 200 for s in res.malformed_samples)


def test_malformed_samples_capped_at_five():
    bad = "\n".join("| **[Acme](https://a.example)** |  | X | Remote | Dec 1 |" for _ in range(9))
    text = "| Company | Job Title | Location | Work Model | Date Posted |\n| - | - | - | - | - |\n" + bad
    res = parse_readme(text)
    assert res.malformed_row_count == 9
    assert len(res.malformed_samples) == 5


def test_unrecognized_job_header_is_reported():
    res = parse_readme(fixture("unsupported.md"))
    assert res.parser_kind == "none" and not res.rows
    assert res.unsupported_headers == ["Company | Title | Salary | Deadline"]
