import json
import sqlite3

import pytest

import review
from db import classification as cls
from db import store
from ingest.dedupe import dedupe
from ingest.normalize import normalize

T1 = "2027-01-02T12:00:00Z"
T2 = "2027-01-03T12:00:00Z"


def job(ext, title, company="Acme", slug="acme"):
    return normalize({"external_id": ext, "title": title, "company": company, "location": "Remote",
                      "description": "", "apply_url": f"https://{slug}.example/jobs/{ext}", "posted_at": "2026-12-01"},
                     ats="greenhouse", company_slug=slug, fetched_at=T1)


def seed(db, *titles):
    store.upsert_groups(db, dedupe([job(str(i), t) for i, t in enumerate(titles)]), T1)
    return {t: store.job_id("greenhouse", str(i)) for i, t in enumerate(titles)}


def row(db, jid):
    cols = "category, subcategory, classification_status, classification_source, classification_version, seniority"
    return db.query(f"SELECT {cols} FROM jobs WHERE id = ?", (jid,))[0]


def test_ingest_classifies_every_job(db):
    ids = seed(db, "Senior Data Scientist", "Account Executive", "Chief of Staff")
    assert row(db, ids["Senior Data Scientist"]) == ("data", "data-scientist", "classified", "rules", "1.0", "senior")
    assert row(db, ids["Account Executive"])[2] == "non_cs"
    assert row(db, ids["Chief of Staff"])[2] == "uncategorized"
    assert db.query("SELECT COUNT(*) FROM jobs")[0][0] == 3  # nothing dropped


def test_override_survives_reingest_and_reclassify_all(db):
    ids = seed(db, "Chief of Staff")
    jid = ids["Chief of Staff"]
    cls.set_override(db, jid, "classified", T1, "technical-program-manager", note="runs eng planning")
    assert row(db, jid)[:4] == ("technical-product", "technical-program-manager", "classified", "override")
    store.upsert_groups(db, dedupe([job("0", "Chief of Staff")]), T2)  # re-ingest
    assert row(db, jid)[3] == "override"
    cls.reclassify_batch(db, T2)
    assert row(db, jid)[1] == "technical-program-manager"
    ev = json.loads(db.query("SELECT classification_evidence FROM jobs WHERE id = ?", (jid,))[0][0])
    assert ev["override_note"] == "runs eng planning"
    assert ev["rules_result"]["status"] == "uncategorized"


def test_clear_override_returns_to_rules(db):
    jid = seed(db, "Data Scientist")["Data Scientist"]
    cls.set_override(db, jid, "non_cs", T1, note="actually marketing")
    assert row(db, jid)[2:4] == ("non_cs", "override")
    assert cls.clear_override(db, jid, T2) is True
    assert row(db, jid)[1:4] == ("data-scientist", "classified", "rules")


def test_override_rejects_unknown_subcategory_and_job(db):
    jid = seed(db, "Data Scientist")["Data Scientist"]
    with pytest.raises(cls.ReviewError):
        cls.set_override(db, jid, "classified", T1, "astronaut")
    with pytest.raises(cls.ReviewError):
        cls.set_override(db, "j_missing", "non_cs", T1)


def test_override_table_check_constraint(db):
    jid = seed(db, "Data Scientist")["Data Scientist"]
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO classification_overrides (job_id, status, category, subcategory, created_at, "
                   "updated_at) VALUES (?, 'non_cs', 'data', 'data-scientist', ?, ?)", (jid, T1, T1))


def test_queue_filters_and_excludes_overrides(db):
    ids = seed(db, "Chief of Staff", "Developer", "Researcher", "Data Scientist")
    got = [r[2] for r in cls.queue(db, cls.QueueFilter())]
    assert sorted(got) == ["Chief of Staff", "Developer", "Researcher"]
    assert [r[2] for r in cls.queue(db, cls.QueueFilter(title="dev"))] == ["Developer"]
    assert [r[2] for r in cls.queue(db, cls.QueueFilter(max_confidence=0.0))] == ["Chief of Staff"]
    cls.set_override(db, ids["Developer"], "classified", T1, "software-developer")
    assert "Developer" not in [r[2] for r in cls.queue(db, cls.QueueFilter())]


def test_reclassify_batches_are_resumable_and_idempotent(db):
    titles = [f"Software Engineer {i}" for i in range(7)]
    seed(db, *titles)
    db.execute("UPDATE jobs SET classification_status = 'pending', category = NULL, subcategory = NULL, "
               "classification_version = NULL")
    db.commit()
    changes, last = cls.reclassify_batch(db, T2, batch=3, stale_only=True, dry_run=True)
    assert len(changes) == 3
    assert db.query("SELECT COUNT(*) FROM jobs WHERE classification_status = 'pending'")[0][0] == 7  # dry run
    after, seen = "", 0
    while True:
        changes, last = cls.reclassify_batch(db, T2, after=after, batch=3, stale_only=True)
        if not last:
            break
        seen += len(changes)
        after = last
    assert seen == 7
    assert db.query("SELECT COUNT(*) FROM jobs WHERE classification_status = 'classified'")[0][0] == 7
    assert cls.reclassify_batch(db, T2, batch=100, stale_only=True) == ([], "")
    assert cls.reclassify_batch(db, T2, batch=100)[0] == []  # second full pass changes nothing


def test_cli_end_to_end(tmp_path, capsys):
    url = f"sqlite:///{tmp_path / 'jobs.db'}"
    db = store.connect(url)
    ids = seed(db, "Chief of Staff", "Data Scientist")
    db.close()
    assert review.main(["--database-url", url, "queue"]) == 0
    assert "Chief of Staff" in capsys.readouterr().out
    assert review.main(["--database-url", url, "assign", ids["Data Scientist"], "data-analyst"]) == 2
    assert "use `override`" in capsys.readouterr().err
    assert review.main(["--database-url", url, "assign", ids["Chief of Staff"], "technical-program-manager"]) == 0
    assert review.main(["--database-url", url, "non-cs", ids["Data Scientist"], "--note", "x"]) == 0
    assert review.main(["--database-url", url, "backfill", "--dry-run"]) == 0
    assert review.main(["--database-url", url, "stats"]) == 0
    out = capsys.readouterr().out
    assert '"overrides": 2' in out
    assert review.main(["--database-url", url, "show", ids["Chief of Staff"]]) == 0
    assert '"classification_source": "override"' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        review.main(["--database-url", url, "override", ids["Chief of Staff"], "data-analyst"])  # --note required


def test_migration_from_0001_keeps_rows(tmp_path):
    """A database created before 0002 keeps every row, id and URL; new columns start as pending."""
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    con.executescript((store.MIGRATIONS / "0001_init.sql").read_text())
    con.execute("INSERT INTO schema_migrations VALUES ('0001_init', 'x')")
    con.execute(
        "INSERT INTO jobs (id, ats, company_slug, external_id, title, company, apply_url, apply_url_kind, fetched_at, "
        "first_seen_at, last_seen_at, title_norm, company_norm, location_norm) VALUES ('j_old', 'lever', 'acme', "
        "'aa', 'Software Engineer', 'Acme', 'https://jobs.lever.co/acme/aa', 'ats', 't', 't', 't', 'x', 'y', 'z')")
    con.commit()
    con.close()
    db = store.connect(f"sqlite:///{path}")
    assert db.query("SELECT id, apply_url, classification_status, seniority FROM jobs") == [
        ("j_old", "https://jobs.lever.co/acme/aa", "pending", "unknown")]
    cls.reclassify_batch(db, T2, stale_only=True)
    assert row(db, "j_old")[1] == "software-engineer"
    assert db.query("SELECT apply_url FROM jobs WHERE id = 'j_old'")[0][0] == "https://jobs.lever.co/acme/aa"
    db.close()


def test_migration_files_respect_dialect(tmp_path, monkeypatch):
    for name in ("0001_a.sql", "0002_b.sqlite.sql", "0002_b.postgres.sql"):
        (tmp_path / name).write_text("SELECT 1;")
    monkeypatch.setattr(store, "MIGRATIONS", tmp_path)
    assert [(v, p.name) for v, p in store.migration_files("sqlite")] == [("0001_a", "0001_a.sql"),
                                                                        ("0002_b", "0002_b.sqlite.sql")]
    assert [p.name for _, p in store.migration_files("postgres")] == ["0001_a.sql", "0002_b.postgres.sql"]
    (tmp_path / "0003_c.oracle.sql").write_text("")
    with pytest.raises(ValueError):
        store.migration_files("sqlite")
