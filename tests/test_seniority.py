import pytest

from ingest.enrich.seniority import LEVELS, seniority


@pytest.mark.parametrize("title, level, track", [
    ("Software Engineer", "unknown", "ic"),
    ("Software Engineer Intern", "intern", "ic"),
    ("PhD Data Scientist, Intern", "intern", "ic"),
    ("Software Engineer, New Grad", "entry", "ic"),
    ("Junior Developer", "entry", "ic"),
    ("Associate Backend Engineer", "entry", "ic"),
    ("Software Engineer I", "entry", "ic"),
    ("iOS Engineer II", "mid", "ic"),
    ("Software Engineer III", "unknown", "ic"),
    ("Senior Software Engineer", "senior", "ic"),
    ("Sr. Data Scientist", "senior", "ic"),
    ("Staff Engineer", "staff", "ic"),
    ("Senior Staff Machine Learning Engineer", "staff", "ic"),
    ("Principal Engineer", "principal", "ic"),
    ("Distinguished Engineer", "principal", "ic"),
    ("Lead Data Engineer", "lead", "ic"),
    ("Technical Program Manager", "unknown", "ic"),
    ("Senior Product Manager", "senior", "ic"),
    ("Account Manager", "unknown", "ic"),
    ("Engineering Manager", "manager", "management"),
    ("Senior Engineering Manager", "manager", "management"),
    ("Manager, Data Science", "manager", "management"),
    ("Director of Engineering", "director", "management"),
    ("Associate Director, Platform", "director", "management"),
    ("Head of AI", "director", "management"),
    ("VP of Engineering", "executive", "management"),
    ("Chief Technology Officer", "executive", "management"),
    ("Sr. Software Engineer - Storage I/O", "senior", "ic"),
])
def test_seniority(title, level, track):
    s = seniority(title)
    assert (s.level, s.track) == (level, track)
    assert s.level in LEVELS


def test_empty_title():
    assert seniority("").level == "unknown"
    assert seniority(None).level == "unknown"
