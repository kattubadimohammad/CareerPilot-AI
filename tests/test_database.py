"""Tests for the ownership-aware SQLite persistence layer."""
import sqlite3

import pytest

from src.database import Database, LEGACY_USER_ID


@pytest.fixture
def temp_db(tmp_path):
    return Database(db_path=tmp_path / "test.db")


def add_resume(db, user_id, name="Test User"):
    return db.save_resume(
        user_id=user_id,
        filename="resume.pdf",
        file_type="pdf",
        raw_text="Sample resume",
        candidate_name=name,
        parsed_data={"skills": ["Python"]},
    )


def test_save_get_and_list_resume_are_user_scoped(temp_db):
    a_id = add_resume(temp_db, "visitor-a", "A")
    b_id = add_resume(temp_db, "visitor-b", "B")
    assert temp_db.get_resume("visitor-a", a_id)["candidate_name"] == "A"
    assert temp_db.get_resume("visitor-b", a_id) is None
    assert [r["id"] for r in temp_db.list_resumes("visitor-a")] == [a_id]
    assert [r["id"] for r in temp_db.list_resumes("visitor-b")] == [b_id]


def test_all_child_records_are_scoped_and_parent_must_be_owned(temp_db):
    a_resume = add_resume(temp_db, "a")
    b_resume = add_resume(temp_db, "b")
    match_id = temp_db.save_job_match("a", a_resume, "Engineer", "Python", 78.5, {"missing": ["AWS"]})
    interview_id = temp_db.save_interview_session("a", a_resume, "Engineer", {"q": ["Q1"]}, 85)
    roadmap_id = temp_db.save_career_roadmap("a", a_resume, "MLOps", 6, {"milestones": ["M1"]})

    assert temp_db.get_job_match("a", match_id)["match_score"] == 78.5
    assert temp_db.get_job_match("b", match_id) is None
    assert temp_db.get_interview_session("a", interview_id)["target_role"] == "Engineer"
    assert temp_db.get_interview_session("b", interview_id) is None
    assert temp_db.get_career_roadmap("a", roadmap_id)["target_role"] == "MLOps"
    assert temp_db.get_career_roadmap("b", roadmap_id) is None
    assert len(temp_db.list_job_matches("a")) == 1
    assert temp_db.list_job_matches("b") == []
    assert len(temp_db.list_interview_sessions("a")) == 1
    assert temp_db.list_interview_sessions("b") == []
    assert len(temp_db.list_career_roadmaps("a")) == 1
    assert temp_db.list_career_roadmaps("b") == []

    with pytest.raises(ValueError, match="not owned"):
        temp_db.save_job_match("b", a_resume, "Bad", "Bad", 1, {})
    with pytest.raises(ValueError, match="not owned"):
        temp_db.save_interview_session("b", a_resume, "Bad", {})
    with pytest.raises(ValueError, match="not owned"):
        temp_db.save_career_roadmap("b", a_resume, "Bad", 6, {})
    with pytest.raises(ValueError, match="not owned"):
        temp_db.save_job_match("a", 999999, "Bad", "Bad", 1, {})
    assert temp_db.get_resume("b", b_resume) is not None


def test_dashboard_stats_are_user_scoped(temp_db):
    a_resume = add_resume(temp_db, "a")
    add_resume(temp_db, "b")
    temp_db.save_job_match("a", a_resume, "Engineer", "Python", 80, {})
    temp_db.save_interview_session("a", a_resume, "Engineer", {}, 90)
    temp_db.save_career_roadmap("a", a_resume, "MLOps", 6, {})
    assert temp_db.get_dashboard_stats("a") == {
        "resumes_count": 1, "matches_count": 1, "avg_match_score": 80.0,
        "interviews_count": 1, "avg_interview_score": 90.0, "roadmaps_count": 1,
    }
    assert temp_db.get_dashboard_stats("b") == {
        "resumes_count": 1, "matches_count": 0, "avg_match_score": 0.0,
        "interviews_count": 0, "avg_interview_score": 0.0, "roadmaps_count": 0,
    }


def test_delete_is_owner_checked_and_cascades_only_owned_rows(temp_db):
    a_resume = add_resume(temp_db, "a")
    b_resume = add_resume(temp_db, "b")
    a_match = temp_db.save_job_match("a", a_resume, "A", "A", 1, {})
    b_match = temp_db.save_job_match("b", b_resume, "B", "B", 2, {})
    temp_db.save_interview_session("a", a_resume, "A", {})
    temp_db.save_career_roadmap("a", a_resume, "A", 6, {})

    denied = temp_db.delete_resume_and_associated("b", a_resume)
    assert denied == {
        "resumes_deleted": 0, "matches_deleted": 0,
        "interviews_deleted": 0, "roadmaps_deleted": 0,
    }
    assert temp_db.get_resume("a", a_resume) is not None
    deleted = temp_db.delete_resume_and_associated("a", a_resume)
    assert deleted == {
        "resumes_deleted": 1, "matches_deleted": 1,
        "interviews_deleted": 1, "roadmaps_deleted": 1,
    }
    assert temp_db.get_resume("a", a_resume) is None
    assert temp_db.get_job_match("a", a_match) is None
    assert temp_db.get_job_match("b", b_match) is not None
    assert temp_db.get_resume("b", b_resume) is not None


def test_delete_refuses_mismatched_child_and_preserves_all_rows(temp_db):
    resume_id = add_resume(temp_db, "owner-a")
    with temp_db.get_connection() as conn:
        conn.execute(
            """INSERT INTO job_matches
               (user_id, resume_id, job_title, job_description, match_score, match_data)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("owner-b", resume_id, "foreign child", "desc", 50, "{}"),
        )
    with pytest.raises(RuntimeError, match="different owner"):
        temp_db.delete_resume_and_associated("owner-a", resume_id)
    assert temp_db.get_resume("owner-a", resume_id) is not None
    with temp_db.get_connection() as conn:
        row = conn.execute(
            "SELECT resume_id, user_id FROM job_matches WHERE resume_id = ?", (resume_id,)
        ).fetchone()
    assert row["resume_id"] == resume_id
    assert row["user_id"] == "owner-b"


def test_legacy_rows_are_quarantined_and_migration_is_repeatable(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE resumes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL, file_type TEXT NOT NULL, raw_text TEXT NOT NULL,
            candidate_name TEXT, parsed_data TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO resumes (filename, file_type, raw_text, candidate_name, parsed_data)
        VALUES ('old.pdf', 'pdf', 'private text', 'Legacy', '{}');
    """)
    conn.close()

    db = Database(path)
    with db.get_connection() as conn:
        row = conn.execute("SELECT user_id, raw_text FROM resumes WHERE id = 1").fetchone()
        assert row["user_id"] == LEGACY_USER_ID
        assert row["raw_text"] == "private text"
        versions = conn.execute("SELECT version FROM schema_migrations").fetchall()
        assert [r["version"] for r in versions] == [2]

    db.init_db()
    with db.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM resumes").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
    assert db.list_resumes("new-visitor") == []


def test_migration_rolls_back_when_existing_user_id_has_wrong_type(tmp_path):
    path = tmp_path / "bad-schema.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE resumes (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, filename TEXT NOT NULL,
            file_type TEXT NOT NULL, raw_text TEXT NOT NULL, candidate_name TEXT,
            parsed_data TEXT NOT NULL
        );
    """)
    conn.close()

    with pytest.raises(RuntimeError, match="must be TEXT"):
        Database(path)
    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        assert "job_matches" not in tables
        assert "schema_migrations" not in tables
    finally:
        conn.close()


def test_user_id_is_mandatory(temp_db):
    with pytest.raises(ValueError, match="user_id"):
        temp_db.list_resumes("")
    with pytest.raises(ValueError, match="user_id"):
        temp_db.get_dashboard_stats(None)

def test_sqlite_pragmas(temp_db):
    """Verify WAL journal mode and foreign-key enforcement."""
    with temp_db.get_connection() as conn:
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]

    assert journal.lower() == "wal"
    assert foreign_keys == 1

