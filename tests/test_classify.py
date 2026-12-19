from job_feed.classify import category, classify, role_track
from job_feed.parsers.markdown_tables import parse_readme
from tests.conftest import fixture


def verdict(name, description="", fork=False):
    return classify(parse_readme(fixture(name)), description, fork)


def test_tables_decide_the_class():
    assert verdict("category.md").classification == "category_5col"
    assert verdict("h1b.md").classification == "h1b_7col"


def test_directory_repo_is_registered_not_parsed():
    v = verdict("directory.md", "Summary of internship jobs in different industries")
    assert v.classification == "directory" and v.parser_kind == "none"


def test_unrelated_repo_is_excluded():
    assert verdict("unrelated.md", "A universal data replication platform", fork=True).classification == "unrelated"
    assert verdict("unrelated.md", "A universal data replication platform").classification == "unrelated"


def test_unknown_table_is_unsupported_with_reason():
    v = verdict("unsupported.md", "Collection of 2026 jobs in Widgets!")
    assert v.classification == "unsupported"
    assert "Company | Title | Salary | Deadline" in v.reason


def test_role_track_and_category_from_text_not_year():
    assert role_track("Collection of 2026 internships in Sales!") == "internship"
    assert role_track("Collection of 2026 New Grad Jobs in Sales!") == "new_grad"
    assert role_track("A collection of jobs") == "unknown"
    assert category("Collection of 2026 internships in Accounting and Finance!", "", "x") == "Accounting and Finance"
    assert category("", "# 2026 Widgets\n", "2026-Widget-Tools-Internship") == "Widget Tools"
