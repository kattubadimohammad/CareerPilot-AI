"""Account registration and login helpers for the optional authenticated mode."""
import re
import time
import uuid
from typing import Optional, Tuple

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from src.database import Database


_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_PASSWORD_MIN_LENGTH = 12
_PASSWORD_MAX_LENGTH = 128


class AuthService:
    """Argon2id account authentication with per-email temporary lockout."""

    def __init__(self, database: Database):
        self.db = database
        self.hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
        # Equalize unknown-account login work without retaining a real user's hash.
        self._dummy_hash = self.hasher.hash("not-a-real-user-password")

    @staticmethod
    def normalize_email(email: str) -> str:
        return (email or "").strip().lower()

    def register(self, email: str, password: str, confirm_password: str) -> Tuple[bool, str]:
        normalized = self.normalize_email(email)
        if not _EMAIL_RE.fullmatch(normalized):
            return False, "Enter a valid email address."
        if not isinstance(password, str) or not (_PASSWORD_MIN_LENGTH <= len(password) <= _PASSWORD_MAX_LENGTH):
            return False, f"Password must contain between {_PASSWORD_MIN_LENGTH} and {_PASSWORD_MAX_LENGTH} characters."
        if password != confirm_password:
            return False, "Passwords do not match."
        password_hash = self.hasher.hash(password)
        try:
            self.db.create_account(str(uuid.uuid4()), normalized, password_hash)
        except Exception as exc:
            # Do not expose database internals or distinguish account enumeration details.
            from sqlite3 import IntegrityError
            is_unique_violation = (
                exc.__class__.__name__ == "UniqueViolation"
                or getattr(exc, "sqlstate", None) == "23505"
            )
            if isinstance(exc, IntegrityError) or is_unique_violation:
                return False, "An account with this email may already exist."
            raise
        return True, "Account created. Sign in with your email and password."

    def authenticate(self, email: str, password: str) -> Tuple[Optional[dict], str]:
        normalized = self.normalize_email(email)
        if not _EMAIL_RE.fullmatch(normalized):
            return None, "Enter a valid email address and password."
        now = time.time()
        locked_until = self.db.get_login_lock(normalized, now)
        if locked_until:
            remaining = max(1, int((locked_until - now + 59) // 60))
            return None, f"Too many failed attempts. Try again in about {remaining} minute(s)."

        account = self.db.get_account_by_email(normalized)
        # Bound attacker-controlled input before invoking the memory-hard hash verifier.
        supplied_password = password if isinstance(password, str) else ""
        oversized_password = len(supplied_password) > _PASSWORD_MAX_LENGTH
        if oversized_password:
            supplied_password = ""
        stored_hash = account["password_hash"] if account else self._dummy_hash
        try:
            valid = self.hasher.verify(stored_hash, supplied_password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            valid = False

        if not account or not valid or oversized_password:
            self.db.record_login_failure(normalized, now)
            return None, "Email or password is incorrect."
        self.db.clear_login_failures(normalized)
        return {"id": account["id"], "email": account["email"]}, "Signed in successfully."
