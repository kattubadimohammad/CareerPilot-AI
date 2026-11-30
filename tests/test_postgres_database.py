"""Unit tests for the PostgreSQL repository adapter without a live DB."""
import pytest

from src.postgres_database import PostgresDatabase
from src.postgres_storage import PostgresConfig


class FakeResult:
    rowcount = 1

    def fetchone(self):
        return {"id": "account-1", "email": "user@example.com",
                "password_hash": "hash", "created_at": "now"}

    def fetchall(self):
        return []


class FakeConnection:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=None):
        self.calls.append((query, params))
        return FakeResult()


def make_db():
    fake = FakeConnection()
    seen = {}

    def connect(dsn, **kwargs):
        seen["dsn"] = dsn
        seen.update(kwargs)
        return fake

    config = PostgresConfig.from_env({
        "CAREERPILOT_DATABASE_URL": "postgresql://user:secret@db.example.com/app"
    })
    return PostgresDatabase(config=config, connect=connect), fake, seen


def test_adapter_exposes_complete_database_repository_interface():
    db, _, _ = make_db()
    expected = {
        "create_account", "get_account_by_email", "get_login_lock",
        "record_login_failure", "clear_login_failures", "save_resume",
        "get_resume", "list_resumes", "delete_resume_and_associated",
        "delete_resume", "save_job_match", "get_job_match", "list_job_matches",
        "save_interview_session", "get_interview_session", "list_interview_sessions",
        "save_career_roadmap", "get_career_roadmap", "list_career_roadmaps",
        "get_dashboard_stats",
    }
    assert expected.issubset(set(dir(db)))


@pytest.mark.parametrize("operation", [
    lambda db: db.get_resume("", 1),
    lambda db: db.list_resumes(" "),
    lambda db: db.get_dashboard_stats(""),
    lambda db: db.save_resume("", "a.pdf", "pdf", "text", "A", {}),
])
def test_user_owned_operations_reject_empty_owner_before_database_access(operation):
    db, fake, _ = make_db()
    with pytest.raises(ValueError, match="user_id"):
        operation(db)
    assert fake.calls == []


def test_account_lookup_normalizes_email_and_uses_parameterized_query():
    db, fake, seen = make_db()
    account = db.get_account_by_email("  USER@Example.com ")
    assert account["id"] == "account-1"
    query, params = fake.calls[0]
    assert "WHERE email = %s" in query
    assert params == ("user@example.com",)
    assert seen["row_factory"] is not None


def test_resume_json_serialization_rejects_non_finite_values():
    db, fake, _ = make_db()
    with pytest.raises(ValueError):
        db.save_resume("owner-1", "a.pdf", "pdf", "text", "A", {"score": float("nan")})
    assert fake.calls == []


def test_repository_queries_scope_record_reads_to_user_id():
    db, fake, _ = make_db()
    db.get_job_match("owner-7", 42)
    query, params = fake.calls[0]
    assert "WHERE id=%s AND user_id=%s" in query
    assert params == (42, "owner-7")
