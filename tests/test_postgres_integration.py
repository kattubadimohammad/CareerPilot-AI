
"""Real PostgreSQL integration tests (SEC-10).

Set CAREERPILOT_TEST_DATABASE_URL to the approved disposable PostgreSQL database.
The test suite creates the schema and clears only the dedicated test tables.
"""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlparse

import pytest

from src.database import Database
from scripts.migrate_sqlite_to_postgres import migrate_sqlite_to_postgres
from src.postgres_database import PostgresDatabase
from src.postgres_storage import PostgresConfig, apply_postgres_migrations

# Only the dedicated Neon integration-test branch is permitted.
APPROVED_TEST_HOST = (
    "ep-ancient-wind-bi8faet0.c-5.ap-southeast-1.aws.neon.tech"
)

# GitHub Actions uses an isolated PostgreSQL service container.
CI_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

DATABASE_URL = os.environ.get("CAREERPILOT_TEST_DATABASE_URL", "").strip()

# Reject unexpected database hosts before any database operation.
if DATABASE_URL:
    parsed_url = urlparse(DATABASE_URL)
    hostname = (parsed_url.hostname or "").lower()

    neon_test_database = hostname == APPROVED_TEST_HOST

    ci_test_database = (
        os.environ.get("CI", "").lower() == "true"
        and hostname in CI_LOCAL_HOSTS
        and parsed_url.port == 5432
        and parsed_url.path.rstrip("/") == "/careerpilot_test"
    )

    if not (neon_test_database or ci_test_database):
        raise RuntimeError(
            "Unsafe integration-test database. "
            "Only the approved Neon test branch or isolated GitHub Actions "
            "careerpilot_test database is permitted."
        )

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="CAREERPILOT_TEST_DATABASE_URL is not configured",
)

@pytest.fixture(scope="session")
def postgres_config():
    return PostgresConfig(dsn=DATABASE_URL)

@pytest.fixture(scope="session", autouse=True)
def postgres_schema(postgres_config):
    import psycopg

    applied = apply_postgres_migrations(postgres_config)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT version FROM careerpilot_schema_migrations ORDER BY version"
            )
            versions = [row[0] for row in cur.fetchall()]

    assert "001" in versions
    assert applied == [] or all(name.startswith("001_") for name in applied)

@pytest.fixture()
def db(postgres_config):
    import psycopg

    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """TRUNCATE TABLE
               career_roadmaps, interview_sessions, job_matches, resumes,
               auth_login_attempts, users RESTART IDENTITY CASCADE"""
        )

        # Reset the migration marker in the disposable integration-test database.
        conn.execute(
            "DROP TABLE IF EXISTS careerpilot_data_migrations"
        )

    return PostgresDatabase(config=postgres_config)

def owner(prefix="user"):
    return f"{prefix}-{uuid.uuid4()}"

def test_real_postgres_migrations_are_idempotent(postgres_config):
    assert apply_postgres_migrations(postgres_config) == []

def test_repository_round_trip_and_dashboard_stats(db):
    user_id = owner()
    db.create_account(user_id, "  PERSON@Example.com ", "argon-hash")
    account = db.get_account_by_email("person@example.com")
    assert account["id"] == user_id
    assert account["email"] == "person@example.com"

    resume_id = db.save_resume(
        user_id, "resume.pdf", "pdf", "Analyst resume", "Candidate",
        {"skills": ["SQL", "Python"], "score": 91},
    )
    assert db.get_resume(user_id, resume_id)["parsed_data"]["score"] == 91
    assert len(db.list_resumes(user_id)) == 1

    match_id = db.save_job_match(
        user_id, resume_id, "Data Analyst", "Role description", 87.5,
        {"matched_skills": ["SQL"]},
    )
    interview_id = db.save_interview_session(
        user_id, resume_id, "Data Analyst", {"questions": 4}, 82.0
    )
    roadmap_id = db.save_career_roadmap(
        user_id, resume_id, "Senior Analyst", 6, {"milestones": ["SQL", "BI"]}
    )

    assert db.get_job_match(user_id, match_id)["match_data"]["matched_skills"] == ["SQL"]
    assert db.get_interview_session(user_id, interview_id)["session_data"]["questions"] == 4
    assert db.get_career_roadmap(user_id, roadmap_id)["roadmap_data"]["milestones"] == ["SQL", "BI"]

    stats = db.get_dashboard_stats(user_id)
    assert stats == {
        "resumes_count": 1,
        "matches_count": 1,
        "avg_match_score": 87.5,
        "interviews_count": 1,
        "avg_interview_score": 82.0,
        "roadmaps_count": 1,
    }

def test_user_isolation_and_parent_resume_ownership(db):
    owner_a, owner_b = owner("a"), owner("b")
    resume_id = db.save_resume(owner_a, "a.pdf", "pdf", "text", "A", {})
    match_id = db.save_job_match(owner_a, resume_id, "Role", "Description", 70, {})

    assert db.get_resume(owner_b, resume_id) is None
    assert db.get_job_match(owner_b, match_id) is None
    assert db.list_resumes(owner_b) == []
    assert db.get_dashboard_stats(owner_b)["resumes_count"] == 0

    with pytest.raises(ValueError, match="not owned"):
        db.save_job_match(owner_b, resume_id, "Role", "Description", 70, {})

def test_login_failure_lockout_and_clear(db):
    email = f"{uuid.uuid4()}@example.com"
    now = 1_800_000_000.0

    for attempt in range(5):
        db.record_login_failure(email, now + attempt)

    assert db.get_login_lock(email, now + 5) == now + 4 + 900

    db.clear_login_failures(email)
    assert db.get_login_lock(email, now + 5) is None

def test_resume_deletion_removes_owned_children_only(db):
    owner_a, owner_b = owner("a"), owner("b")
    resume_a = db.save_resume(owner_a, "a.pdf", "pdf", "text", "A", {})
    resume_b = db.save_resume(owner_b, "b.pdf", "pdf", "text", "B", {})
    db.save_job_match(owner_a, resume_a, "A role", "A desc", 80, {})
    db.save_interview_session(owner_a, resume_a, "A role", {}, 80)
    db.save_career_roadmap(owner_a, resume_a, "A role", 6, {})
    db.save_job_match(owner_b, resume_b, "B role", "B desc", 90, {})

    result = db.delete_resume_and_associated(owner_a, resume_a)
    assert result == {
        "resumes_deleted": 1,
        "matches_deleted": 1,
        "interviews_deleted": 1,
        "roadmaps_deleted": 1,
    }

    assert db.get_resume(owner_a, resume_a) is None
    assert len(db.list_job_matches(owner_b)) == 1
    assert db.get_resume(owner_b, resume_b) is not None

def test_real_sqlite_to_postgres_data_migration(tmp_path, db, postgres_config):
    """Exercise the actual one-time copy against the disposable PostgreSQL service."""
    sqlite_path = tmp_path / "source.db"
    source_db = Database(sqlite_path)
    user_id = owner("migration")

    source_db.create_account(
        user_id, "Migration.User@Example.com", "argon-hash"
    )
    resume_id = source_db.save_resume(
        user_id, "resume.pdf", "pdf", "Analyst resume", "Candidate",
        {"skills": ["SQL", "Python"], "score": 93},
    )
    match_id = source_db.save_job_match(
        user_id, resume_id, "Data Analyst", "Role description", 89.5,
        {"matched_skills": ["SQL", "Python"]},
    )
    interview_id = source_db.save_interview_session(
        user_id, resume_id, "Data Analyst", {"answers": ["structured"]}, 84.0
    )
    roadmap_id = source_db.save_career_roadmap(
        user_id, resume_id, "Senior Analyst", 9, {"milestones": ["SQL", "BI"]}
    )

    result = migrate_sqlite_to_postgres(sqlite_path, postgres_config)

    assert result["status"] == "completed"
    assert result["source_integrity"] == "ok"
    assert result["row_counts"] == {
        "users": 1,
        "auth_login_attempts": 0,
        "resumes": 1,
        "job_matches": 1,
        "interview_sessions": 1,
        "career_roadmaps": 1,
    }
    assert result["destination_counts"] == result["row_counts"]

    account = db.get_account_by_email("migration.user@example.com")
    assert account["id"] == user_id
    assert account["password_hash"] == "argon-hash"

    resume = db.get_resume(user_id, resume_id)
    assert resume["parsed_data"] == {"skills": ["SQL", "Python"], "score": 93}

    assert db.get_job_match(user_id, match_id)["match_data"] == {
        "matched_skills": ["SQL", "Python"]
    }
    assert db.get_interview_session(user_id, interview_id)["session_data"] == {
        "answers": ["structured"]
    }
    assert db.get_career_roadmap(user_id, roadmap_id)["roadmap_data"] == {
        "milestones": ["SQL", "BI"]
    }

    assert db.get_dashboard_stats(user_id) == {
        "resumes_count": 1,
        "matches_count": 1,
        "avg_match_score": 89.5,
        "interviews_count": 1,
        "avg_interview_score": 84.0,
        "roadmaps_count": 1,
    }

    # The migration is deliberately one-time and refuses a second copy.
    from scripts.migrate_sqlite_to_postgres import MigrationError

    with pytest.raises(MigrationError, match="already completed"):
        migrate_sqlite_to_postgres(sqlite_path, postgres_config)

def test_concurrent_login_failures_are_not_lost(db):
    from concurrent.futures import ThreadPoolExecutor

    email = f"{uuid.uuid4()}@example.com"
    now = 1_800_000_000.0
    attempts = 12

    # Each worker opens its own PostgreSQL connection through the repository.
    # All calls race against the initially absent email row.
    with ThreadPoolExecutor(max_workers=attempts) as pool:
        list(pool.map(
            lambda _: db.record_login_failure(email, now),
            range(attempts),
        ))

    with db._connection() as conn:
        row = conn.execute(
            "SELECT failures, window_started_at, locked_until "
            "FROM auth_login_attempts WHERE email = %s",
            (email,),
        ).fetchone()

    assert row["failures"] == attempts
    assert row["window_started_at"] == now
    # Attempts after the fifth progressively escalate, capped at one hour.
    assert row["locked_until"] == now + 3600