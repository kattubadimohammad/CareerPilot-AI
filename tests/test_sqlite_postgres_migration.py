"""SEC-08 tests for safe SQLite-to-PostgreSQL migration preparation."""
import sqlite3

import pytest

from src.database import Database
from scripts.migrate_sqlite_to_postgres import (
    MigrationError,
    _insert_sql,
    _open_sqlite_readonly,
    _prepare_row,
    _strict_json_text,
    _validate_source,
    migrate_sqlite_to_postgres,
)
from src.postgres_storage import PostgresConfig


def make_source(path):
    db = Database(path)
    resume_id = db.save_resume(
        "owner-1", "resume.pdf", "pdf", "resume text", "Candidate",
        {"skills": ["Python"], "score": 90},
    )
    db.save_job_match("owner-1", resume_id, "Analyst", "SQL", 88, {"matched": ["SQL"]})
    db.save_interview_session("owner-1", resume_id, "Analyst", {"answers": ["A"]}, 91)
    db.save_career_roadmap("owner-1", resume_id, "Senior Analyst", 6, {"milestones": ["M1"]})
    db.create_account("owner-1", "user@example.com", "argon-hash")
    return resume_id


def test_source_snapshot_validation_and_row_preparation(tmp_path):
    path = tmp_path / "source.db"
    make_source(path)
    source = _open_sqlite_readonly(path)
    try:
        counts = _validate_source(source)
        assert counts == {
            "users": 1, "auth_login_attempts": 0, "resumes": 1,
            "job_matches": 1, "interview_sessions": 1, "career_roadmaps": 1,
        }
        row = source.execute("SELECT * FROM resumes").fetchone()
        prepared = _prepare_row("resumes", row)
        assert '"skills":["Python"]' in prepared[6]
    finally:
        source.rollback()
        source.close()


@pytest.mark.parametrize("value", ["{bad json}", '{"score": NaN}', ""])
def test_invalid_json_is_rejected(value):
    with pytest.raises(MigrationError, match="Invalid JSON"):
        _strict_json_text(value, "resumes", "parsed_data")


def test_migration_sql_uses_jsonb_casts():
    sql = _insert_sql("resumes")
    assert "%s::jsonb" in sql
    assert "INSERT INTO resumes" in sql


def test_source_validation_rejects_missing_owner(tmp_path):
    path = tmp_path / "source.db"
    make_source(path)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE resumes SET user_id = ''")
    source = _open_sqlite_readonly(path)
    try:
        with pytest.raises(MigrationError, match="without an owner"):
            _validate_source(source)
    finally:
        source.rollback()
        source.close()


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeTransaction:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class NonEmptyTarget:
    def __init__(self):
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        return FakeTransaction()

    def execute(self, query, params=None):
        self.statements.append((query, params))
        if "careerpilot_data_migrations WHERE" in query:
            return FakeResult(None)
        if query.startswith("SELECT COUNT(*) AS n FROM resumes"):
            return FakeResult({"n": 1})
        return FakeResult({"n": 0})


def test_migration_refuses_nonempty_destination_without_modifying_source(tmp_path):
    path = tmp_path / "source.db"
    make_source(path)
    before = path.read_bytes()
    target = NonEmptyTarget()

    def connect(dsn, **kwargs):
        assert kwargs.get("row_factory") is not None
        return target

    config = PostgresConfig.from_env({
        "CAREERPILOT_DATABASE_URL": "postgresql://user:secret@db.example.com/app"
    })
    with pytest.raises(MigrationError, match="not empty"):
        migrate_sqlite_to_postgres(path, config, connect=connect)
    assert path.read_bytes() == before
    assert not any("INSERT INTO resumes" in query for query, _ in target.statements)
