"""data/board/{cs,other}.json: the homepage's packed, split copy of data/jobs.json (ingest/board_split.py)."""

import json
import os
from pathlib import Path

import pytest

from ingest import board_split
from ingest.export import COLUMNS

FIXTURE = Path(__file__).resolve().parent.parent / "web" / "tests" / "board-v1.json"


def _row(**kw):
    base = dict(id="j_0", title="Engineer", company="Acme", location="NYC", work_model="", posted="2026-12-01",
                url="https://job-boards.greenhouse.io/acme/jobs/1", tracks=1, first_seen="2026-12-01T00:00:00Z",
                role=0, ats="greenhouse", category="software-engineering", subcategory="backend-engineer",
                seniority="mid", work_mode="remote", countries=["US"], remote_scope=None, salary_min=None,
                salary_max=None, salary_currency=None, salary_period=None, visa="unknown",
                classification="classified", company_slug="acme", cities=["New York"], reposts=0, page="")
    base.update(kw)
    return [base[c] for c in COLUMNS]


ROWS = [
    _row(id="j_1", url="https://job-boards.greenhouse.io/acme/jobs/1001", page="/jobs/acme/engineer-0a1b2c3d/"),
    _row(id="j_2", title="Senior Backend Engineer, Payments (Remote)", url="https://job-boards.greenhouse.io/acme/jobs/1002",
         page="/jobs/acme/senior-backend-engineer-payments-remote-deadbeef/", salary_min=150000, salary_max=190000,
         salary_currency="USD", salary_period="year", visa="yes"),
    # a non-ASCII title keeps its page path as is (JS and Python lower-casing may differ)
    _row(id="j_3", title="Ingénieur logiciel", company="Société", company_slug="societe",
         url="https://jobs.lever.co/societe/9f1c", page="/jobs/societe/ing-nieur-logiciel-12345678/", ats="lever"),
    # a page path that is not the derivable one is kept verbatim
    _row(id="j_4", title="Data Engineer", url="https://jobs.ashbyhq.com/acme-two/3e1f", company="Acme Two",
         company_slug="acme-two", ats="ashby", page="/jobs/other-key/data-engineer-00000000/", category="data",
         subcategory=None, remote_scope="US", countries=[], cities=[]),
    # a single-URL company: the prefix is the whole URL
    _row(id="j_5", title="SRE", company="Solo", company_slug="solo", url="https://solo.example/careers/sre",
         page="/jobs/solo/sre-cafebabe/", work_mode="unknown", seniority="unknown", visa="no"),
    _row(id="j_6", title="Account Executive", classification="non_cs", category=None, subcategory=None, page=""),
    _row(id="j_7", title="Chief of Staff", classification="uncategorized", category=None, subcategory=None,
         url="https://job-boards.greenhouse.io/acme/jobs/1007", posted=None),
]
DATA = {"schema": "jobboard/direct-v1", "generated_at": "2026-12-20T00:00:00Z", "columns": COLUMNS,
        "roles": [["software", "Software Engineering"]], "hidden_by_default": [],
        "taxonomy": {"version": "1.0", "categories": [], "subcategories": []}, "jobs": ROWS,
        "counts": {"open": len(ROWS), "companies": 4}}


def fixture_text() -> str:
    parts = board_split.split(DATA)
    doc = {**parts, "expected": {k: board_split.decode(v) for k, v in parts.items()}}
    return json.dumps(doc, ensure_ascii=False, indent=1) + "\n"


def test_split_is_lossless_and_by_classification():
    parts = board_split.split(DATA)
    cs, other = board_split.decode(parts["cs"]), board_split.decode(parts["other"])
    assert cs["jobs"] == [r for r in ROWS if r[COLUMNS.index("classification")] == "classified"]
    assert other["jobs"] == [r for r in ROWS if r[COLUMNS.index("classification")] != "classified"]
    for d in (cs, other):
        assert {k: v for k, v in d.items() if k != "jobs"} == {k: v for k, v in DATA.items() if k != "jobs"}
    with pytest.raises(ValueError):
        board_split.decode({"format": "board-0"})


def test_packing_stores_no_repeated_company_urls_or_derivable_pages():
    cs = board_split.split(DATA)["cs"]
    at = {c: i + 1 for i, c in enumerate(cs["packed"])}
    by_id = {r[at["id"]]: r for r in cs["rows"]}
    assert by_id["j_1"][at["url"]] == "1" and by_id["j_2"][at["url"]] == "2"  # prefix .../acme/jobs/100
    assert by_id["j_1"][at["page"]] == "#0a1b2c3d"
    assert by_id["j_3"][at["page"]] == "/jobs/societe/ing-nieur-logiciel-12345678/"
    assert by_id["j_4"][at["page"]] == "/jobs/other-key/data-engineer-00000000/"
    assert by_id["j_5"][at["url"]] == ""
    assert "company" not in cs["packed"] and isinstance(by_id["j_1"][at["seniority"]], int)


def test_browser_parity_fixture_is_current():
    """web/tests/board-data.test.mjs decodes this file and must get Python's rows exactly.
    Regenerate with: JOBSBOARD_WRITE_FIXTURES=1 uv run pytest tests/test_board_split.py"""
    if os.environ.get("JOBSBOARD_WRITE_FIXTURES"):
        FIXTURE.write_text(fixture_text())
    assert FIXTURE.read_text() == fixture_text()
