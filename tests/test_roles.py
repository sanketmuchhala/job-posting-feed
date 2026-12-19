import pytest

from job_feed.roles import FRONTLINE, LABELS, classify_role


@pytest.mark.parametrize("title, role", [
    ("Associate Software Engineer", "software"),
    ("Full Stack AI Engineer - May 2027 Grads", "ai_ml"),
    ("Machine Learning Engineer Graduate (Risk & Integrity) - 2027 Start", "ai_ml"),
    ("Data Analyst I", "data"),
    ("Cybersecurity Analyst", "security"),
    ("Help Desk Specialist", "it"),
    ("Electrical Engineer I", "hardware"),
    ("Civil Engineering Analyst", "engineering"),
    ("Associate Product Manager", "product"),
    ("Graphic Designer", "design"),
    ("Digital Marketing Coordinator", "marketing"),
    ("Outside Sales Representative", "sales"),
    ("Tax Associate", "finance"),
    ("Business Analyst", "consulting"),
    ("Supply Chain Analyst", "operations"),
    ("Talent Acquisition Coordinator", "hr"),
    ("Paralegal", "legal"),
    ("Clinical Research Coordinator", "healthcare"),
    ("Management Trainee", "management"),
    ("Administrative Assistant", "admin"),
])
def test_professional_roles(title, role):
    assert classify_role(title) == role


@pytest.mark.parametrize("title", [
    "Lot Associate", "Sales Associate", "Parts Specialist", "Customer Service Representative", "Delivery Specialist",
    "Seasonal Task Associate", "Merchandising Specialist", "Team Member", "Teller", "Barista",
    "(CAN) Electronics Associate", "(USA) Tire & Battery Technician - Automotive", "Préposé service à la clientèle",
    "Key Holder", "Subway Sandwich Artist", "Brand Ambassador", "Smart Home Consultant",
])
def test_hourly_and_retail_jobs_go_to_frontline(title):
    assert classify_role(title) == FRONTLINE


def test_every_role_has_a_label():
    assert LABELS[FRONTLINE] == "Hourly, retail & frontline"
    assert classify_role("") == "other" and "other" in LABELS
