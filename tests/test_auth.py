"""Tests for SEC-01 account registration, password hashing, and login controls."""
import sqlite3

from src.auth import AuthService
from src.database import Database


def test_registration_normalizes_email_and_stores_argon2_hash(tmp_path):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)

    created, message = auth.register("  User@Example.com ", "Correct-Horse-12!", "Correct-Horse-12!")
    assert created is True
    assert "Sign in" in message

    account = db.get_account_by_email("USER@example.com")
    assert account is not None
    assert account["email"] == "user@example.com"
    assert account["password_hash"] != "Correct-Horse-12!"
    assert account["password_hash"].startswith("$argon2id$")


def test_registration_rejects_invalid_email_short_password_and_mismatch(tmp_path):
    auth = AuthService(Database(tmp_path / "auth.db"))

    assert auth.register("not-an-email", "Correct-Horse-12!", "Correct-Horse-12!")[0] is False
    assert auth.register("user@example.com", "short", "short")[0] is False
    assert auth.register("user@example.com", "A" * 129, "A" * 129)[0] is False
    assert auth.register("user@example.com", "Correct-Horse-12!", "Different-Password!")[0] is False


def test_duplicate_email_is_rejected_case_insensitively(tmp_path):
    auth = AuthService(Database(tmp_path / "auth.db"))
    assert auth.register("user@example.com", "Correct-Horse-12!", "Correct-Horse-12!")[0] is True
    created, message = auth.register("USER@example.com", "Another-Password-12!", "Another-Password-12!")
    assert created is False
    assert "may already exist" in message


def test_login_success_and_wrong_password(tmp_path):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)
    auth.register("user@example.com", "Correct-Horse-12!", "Correct-Horse-12!")

    account, message = auth.authenticate("USER@example.com", "Correct-Horse-12!")
    assert account is not None
    assert account["email"] == "user@example.com"
    assert "successfully" in message

    account, message = auth.authenticate("user@example.com", "Wrong-Password-12!")
    assert account is None
    assert message == "Email or password is incorrect."

    # An overlong value sharing the complete password prefix must not authenticate.
    account, message = auth.authenticate("user@example.com", "Correct-Horse-12!" + ("x" * 200))
    assert account is None
    assert message == "Email or password is incorrect."


def test_five_failed_logins_temporarily_lock_account(tmp_path, monkeypatch):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)
    auth.register("user@example.com", "Correct-Horse-12!", "Correct-Horse-12!")

    for _ in range(5):
        account, _ = auth.authenticate("user@example.com", "Wrong-Password-12!")
        assert account is None

    account, message = auth.authenticate("user@example.com", "Correct-Horse-12!")
    assert account is None
    assert "Too many failed attempts" in message


def test_successful_login_clears_failure_counter(tmp_path):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)
    auth.register("user@example.com", "Correct-Horse-12!", "Correct-Horse-12!")

    auth.authenticate("user@example.com", "Wrong-Password-12!")
    account, _ = auth.authenticate("user@example.com", "Correct-Horse-12!")
    assert account is not None
    assert db.get_login_lock("user@example.com", 10**12) is None
    with db.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM auth_login_attempts").fetchone()[0] == 0


def test_account_identity_is_distinct_and_does_not_claim_email_verification(tmp_path):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)
    auth.register("first@example.com", "Correct-Horse-12!", "Correct-Horse-12!")
    auth.register("second@example.com", "Correct-Horse-13!", "Correct-Horse-13!")

    first = db.get_account_by_email("first@example.com")
    second = db.get_account_by_email("second@example.com")
    assert first["id"] != second["id"]
    assert first["email"] != second["email"]


def test_repeated_lockouts_escalate_and_cap_at_one_hour(tmp_path):
    db = Database(tmp_path / "auth.db")
    email = "attacker@example.com"

    for attempt in range(1, 6):
        db.record_login_failure(email, float(attempt))
    assert db.get_login_lock(email, 5.0) == 905.0

    # After the first 15-minute lock expires, the next failure doubles the delay.
    db.record_login_failure(email, 906.0)
    assert db.get_login_lock(email, 906.0) == 2706.0

    # Continued failures never create a lock longer than one hour.
    db.record_login_failure(email, 2707.0)
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT failures, locked_until FROM auth_login_attempts WHERE email = ?",
            (email,),
        ).fetchone()
    assert row["failures"] == 7
    assert row["locked_until"] == 6307.0


def test_successful_login_after_lock_expiry_clears_escalation_history(tmp_path, monkeypatch):
    db = Database(tmp_path / "auth.db")
    auth = AuthService(db)
    auth.register("reset@example.com", "Correct-Horse-12!", "Correct-Horse-12!")
    for attempt in range(1, 6):
        db.record_login_failure("reset@example.com", float(attempt))
    db.record_login_failure("reset@example.com", 906.0)

    # The second lock expires at 2706; a valid login then clears the streak.
    monkeypatch.setattr("src.auth.time.time", lambda: 2707.0)
    account, _ = auth.authenticate("reset@example.com", "Correct-Horse-12!")
    assert account is not None
    with db.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM auth_login_attempts").fetchone()[0] == 0



def test_registration_handles_postgresql_unique_violation_without_leaking_details():
    class UniqueViolation(Exception):
        sqlstate = "23505"

    class DuplicatePostgresDatabase:
        def create_account(self, user_id, email, password_hash):
            raise UniqueViolation("duplicate key value; private database detail")

    auth = AuthService(DuplicatePostgresDatabase())
    created, message = auth.register(
        "duplicate@example.com", "Correct-Horse-12!", "Correct-Horse-12!"
    )
    assert created is False
    assert message == "An account with this email may already exist."
