import pytest

from ingest.roles import FRONTLINE, LABELS, classify_role


@pytest.mark.parametrize("title, role", [
    ("Software Engineer, New Grad", "software"), ("Machine Learning Engineer", "ai_ml"), ("Data Analyst", "data"),
    ("Security Engineer", "security"), ("Product Designer", "design"), ("Account Executive", "sales"),
    ("Paralegal", "legal"), ("Sales Associate", FRONTLINE), ("Barista", FRONTLINE), ("", "other"),
])
def test_roles(title, role):
    assert classify_role(title) == role and role in LABELS
