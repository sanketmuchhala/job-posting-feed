"""Classifier unit tests. Titles here are written for the tests (not real postings) unless noted."""

import pytest
import yaml

from ingest.classify import CLASSIFIED, NON_CS, THRESHOLD, UNCATEGORIZED, classify, normalize_title, segments
from ingest.evaluate import evaluate, load_benchmark
from ingest.taxonomy import DEFAULT_PATH, TaxonomyError, load, parse


def sub(title):
    r = classify(title)
    assert r.classification_status == CLASSIFIED, (title, r)
    return r.subcategory


# --- taxonomy -------------------------------------------------------------------------------------------------

def test_taxonomy_loads_ten_categories():
    tax = load()
    assert tax.version == "1.0"
    assert list(tax.categories) == [
        "data", "software-engineering", "ai", "cybersecurity", "cloud-devops", "database", "hardware",
        "technical-product", "engineering-leadership", "research",
    ]
    assert all(tax.categories[c].subcategories for c in tax.categories)


def _raw():
    with open(DEFAULT_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["categories"][0]["subcategories"].append(dict(d["categories"][0]["subcategories"][0])),
     "duplicate slug"),
    (lambda d: d["categories"][1]["subcategories"][0]["aliases"].append("data scientist"), "claimed by both"),
    (lambda d: d["categories"][0]["subcategories"][0].update(qualifiers=["x"], applies_to=["nope"]),
     "applies_to unknown"),
    (lambda d: d["categories"][0]["subcategories"][0].update(related=["nope"]), "related unknown"),
    (lambda d: d["categories"][0]["subcategories"][0].update(patterns=["("]), "bad regex"),
    (lambda d: d["non_cs"].append("data scientist"), "both CS and non-CS"),
    (lambda d: d["categories"][0]["subcategories"][0]["aliases"].append("Data-Scientist"), "lower-case words"),
    (lambda d: d.pop("version"), "version"),
])
def test_taxonomy_integrity_checks(mutate, message):
    d = _raw()
    mutate(d)
    with pytest.raises(TaxonomyError, match=message):
        parse(d)


@pytest.mark.parametrize("path", [
    "tests/fixtures/benchmark_proposed.yml", "tests/fixtures/holdout1_titles.yml", "tests/fixtures/holdout2_titles.yml",
])
def test_fixture_labels_exist_in_taxonomy(path):
    tax = load()
    for it in load_benchmark(path)["titles"]:
        if it["expected_category"] is None:
            assert it["expected_subcategory"] is None
            continue
        assert tax.subcategories[it["expected_subcategory"]].category == it["expected_category"], it


# --- normalization --------------------------------------------------------------------------------------------

def test_normalization_expands_abbreviations():
    assert normalize_title("Sr. SWE") == "senior software engineer"
    assert normalize_title("MLE, GenAI") == "machine learning engineer generative ai"
    assert normalize_title("SRE / DevOps") == "site reliability engineer devops"
    assert normalize_title("Front-End Dev Ops") == "frontend devops"
    assert normalize_title("Storage I/O") == "storage io"
    assert normalize_title("Ingénieur Logiciel") == "ingenieur logiciel"


def test_segments_split_on_separators():
    assert segments("Software Engineer, Payments - New York (Remote)") == [
        "software engineer", "payments", "new york", "remote"]


# --- one or more cases per category ---------------------------------------------------------------------------

@pytest.mark.parametrize("title, expected", [
    # data
    ("Data Scientist", "data-scientist"),
    ("Senior Data Analyst, Growth", "data-analyst"),
    ("Analytics Engineer", "analytics-engineer"),
    ("Data Engineer II", "data-engineer"),
    ("BI Engineer", "business-intelligence-engineer"),
    ("Quantitative Researcher", "quantitative-researcher"),
    ("Software Engineer, Data Platform", "data-platform-engineer"),
    # software engineering
    ("Software Engineer", "software-engineer"),
    ("Software Engineer, Frontend", "frontend-engineer"),
    ("Back-End Developer", "backend-engineer"),
    ("Fullstack Engineer", "full-stack-engineer"),
    ("iOS Developer", "ios-engineer"),
    ("Software Engineer, Android", "android-engineer"),
    ("SDET", "sdet"),
    ("QA Automation Engineer", "test-automation-engineer"),
    ("Embedded Software Engineer", "embedded-software-engineer"),
    ("Compiler Engineer", "compiler-engineer"),
    ("Smart Contract Engineer", "smart-contract-developer"),
    # ai
    ("Machine Learning Engineer", "machine-learning-engineer"),
    ("MLE, Ranking", "machine-learning-engineer"),
    ("Software Engineer, Inference", "inference-engineer"),
    ("Software Engineer, LLMs", "llm-engineer"),
    ("Applied AI Engineer", "applied-ai-engineer"),
    ("Computer Vision Engineer", "computer-vision-engineer"),
    ("Research Scientist, Interpretability", "ai-research-scientist"),
    ("MLOps Engineer", "mlops-engineer"),
    # cybersecurity
    ("Security Engineer", "security-engineer"),
    ("Security Engineer, Application Security", "application-security-engineer"),
    ("AppSec Engineer", "application-security-engineer"),
    ("SOC Analyst", "soc-analyst"),
    ("Penetration Tester", "penetration-tester"),
    ("Security Engineer, Detection & Response", "detection-engineer"),
    ("IAM Engineer", "iam-engineer"),
    # cloud and devops
    ("DevOps Engineer", "devops-engineer"),
    ("SRE", "site-reliability-engineer"),
    ("Cloud Engineer", "cloud-engineer"),
    ("Platform Engineer", "platform-engineer"),
    ("Network Engineer", "network-engineer"),
    ("Software Engineer, Kubernetes", "kubernetes-engineer"),
    # database
    ("DBA", "database-administrator"),
    ("Database Reliability Engineer", "database-reliability-engineer"),
    ("Software Engineer, Storage", "storage-engineer"),
    ("ETL Developer", "etl-developer"),
    # hardware
    ("Hardware Engineer", "hardware-engineer"),
    ("FPGA Engineer", "fpga-engineer"),
    ("Design Verification Engineer", "verification-engineer"),
    ("Robotics Software Engineer", "robotics-software-engineer"),
    ("Firmware Engineer", "firmware-engineer"),
    # technical product
    ("Technical Program Manager", "technical-program-manager"),
    ("Product Manager, AI Platform", "ai-product-manager"),
    ("Solutions Architect", "solutions-architect"),
    ("Sales Engineer", "sales-engineer"),
    ("Developer Advocate", "developer-advocate"),
    ("Technical Writer", "technical-writer"),
    # leadership
    ("Engineering Manager", "engineering-manager"),
    ("Engineering Manager, Machine Learning", "ai-engineering-manager"),
    ("Manager, Software Engineering", "software-engineering-manager"),
    ("Director of Engineering", "director-of-engineering"),
    ("VP of Engineering", "vp-of-engineering"),
    ("Chief Technology Officer", "cto"),
    ("CTO", "cto"),
    ("CISO", "ciso"),
    ("Founding Engineer", "founding-engineer"),
    ("Tech Lead", "technical-lead"),
    # research
    ("Research Scientist", "research-scientist"),
    ("Bioinformatics Scientist", "bioinformatics-engineer"),
    ("Research Software Engineer", "scientific-software-engineer"),
])
def test_category_cases(title, expected):
    assert sub(title) == expected


def test_leadership_keeps_domain_as_related():
    r = classify("Engineering Manager, Machine Learning")
    assert r.category == "engineering-leadership"
    assert "ai" in r.related


def test_more_specific_alias_wins_over_contained_one():
    assert sub("Network Security Engineer") == "network-security-engineer"
    assert sub("Software Engineer - Machine Learning Engineer, Planning") == "machine-learning-engineer"


def test_plural_roles_match():
    assert sub("Manager, Solutions Architects") == "solutions-architect"


# --- non-CS and abstention ------------------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "Account Executive, AI", "Technical Recruiter", "Recruiter, Software Engineering",
    "Senior Manager, Enterprise Sales", "Product Marketing Manager", "Mechanical Engineer",
    "Senior Counsel, Privacy", "Manager, Recruiting - Engineering",
])
def test_non_cs_titles(title):
    r = classify(title)
    assert r.classification_status == NON_CS, r
    assert r.category is None


@pytest.mark.parametrize("title", ["Software Engineer, Marketing Tools", "Software Engineer, Tax", "Sales Engineer"])
def test_cs_head_beats_non_cs_qualifier(title):
    assert classify(title).classification_status == CLASSIFIED


def test_non_cs_word_only_in_qualifier_does_not_make_non_cs():
    r = classify("Operations Coordinator - Legal")
    assert r.classification_status == UNCATEGORIZED


@pytest.mark.parametrize("title", ["Developer", "Researcher", "Systems Engineer", "Chief of Staff", "", "   ", "!!!"])
def test_weak_or_no_signal_is_uncategorized(title):
    r = classify(title)
    assert r.classification_status == UNCATEGORIZED
    assert r.category is None and r.confidence < THRESHOLD


def test_uncategorized_keeps_candidate_for_review():
    r = classify("Researcher")
    assert r.candidate == {"category": "research", "subcategory": "computer-science-researcher"}


def test_weak_alias_specialised_by_qualifier_is_classified():
    assert sub("Researcher, Alignment") == "ai-researcher"


def test_unrelated_tie_abstains():
    r = classify("Penetration Tester / Technical Writer")
    assert r.classification_status == UNCATEGORIZED
    assert any("tie" in x for x in r.reasons)


def test_output_shape_and_determinism():
    a = classify("Senior Staff Software Engineer, Data Warehouse").to_dict()
    b = classify("Senior Staff Software Engineer, Data Warehouse").to_dict()
    assert a == b
    assert a["subcategory"] == "data-warehouse-engineer"
    assert a["seniority"] == "staff"
    assert a["taxonomy_version"] == "1.0"
    assert set(a) >= {"category", "subcategory", "confidence", "matched_keywords", "seniority",
                      "classification_status", "taxonomy_version", "related"}
    assert 0 <= a["confidence"] <= 1


def test_hostile_input_does_not_raise():
    for t in ["<script>alert(1)</script>", "a" * 10000, "Engineer" * 500, "\x00\u202e", None]:
        classify(t)


# --- evaluation rules -----------------------------------------------------------------------------------------

def test_scoring_counts_abstentions_and_false_positives():
    items = [
        {"title": "Data Scientist", "expected_category": "data", "expected_subcategory": "data-scientist"},
        {"title": "Developer", "expected_category": "software-engineering",
         "expected_subcategory": "software-developer"},
        {"title": "Account Executive", "expected_category": None, "expected_subcategory": None},
        {"title": "Software Engineer", "expected_category": None, "expected_subcategory": None},
        {"title": "Chief of Staff", "expected_category": None, "expected_subcategory": None},
    ]
    rep = evaluate(items)
    assert rep["total"] == 5
    assert rep["category_correct"] == 2
    assert len(rep["non_cs_false_positives"]) == 1
    assert rep["statuses"][UNCATEGORIZED] == 2


def test_proposed_benchmark_regression_gate():
    """Gate on the PROPOSED, assistant-labelled benchmark (not the owner's fixture, which was not provided).

    The taxonomy was developed with these titles visible, so this is a regression gate, not an accuracy
    claim; held-out numbers are reported separately. Every title counts; labels are not edited here.
    """
    data = load_benchmark("tests/fixtures/benchmark_proposed.yml")
    assert len(data["titles"]) == 50
    rep = evaluate(data["titles"])
    assert rep["category_correct"] >= 45, rep["misclassifications"]
    assert rep["non_cs_false_positives"] == []
