"""SQLite persistence layer with per-visitor data isolation."""
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "careerpilot.db"
SCHEMA_VERSION = 3
LEGACY_USER_ID = "ownerless"
OWNED_TABLES = ("resumes", "job_matches", "interview_sessions", "career_roadmaps")


class Database:
    """SQLite storage. Every data operation requires an explicit user_id."""

    def __init__(self, db_path: Optional[Path | str] = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    @staticmethod
    def _create_tables(cursor: sqlite3.Cursor) -> None:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS resumes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                candidate_name TEXT,
                parsed_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS job_matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                resume_id INTEGER,
                job_title TEXT NOT NULL,
                job_description TEXT NOT NULL,
                match_score REAL NOT NULL,
                match_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE SET NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS interview_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                resume_id INTEGER,
                target_role TEXT NOT NULL,
                session_data TEXT NOT NULL,
                overall_score REAL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE SET NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS career_roadmaps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                resume_id INTEGER,
                target_role TEXT NOT NULL,
                timeline_months INTEGER DEFAULT 6,
                roadmap_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE SET NULL
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS auth_login_attempts (
                email TEXT PRIMARY KEY COLLATE NOCASE,
                failures INTEGER NOT NULL DEFAULT 0,
                window_started_at REAL NOT NULL,
                locked_until REAL
            )
        """)

    @staticmethod
    def _ensure_user_id_columns(cursor: sqlite3.Cursor) -> None:
        for table in OWNED_TABLES:
            columns = {row["name"]: row for row in cursor.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()}
            if "user_id" not in columns:
                # Existing rows are deliberately quarantined, never assigned to a visitor.
                cursor.execute(
                    f"ALTER TABLE {table} ADD COLUMN user_id TEXT NOT NULL "
                    f"DEFAULT '{LEGACY_USER_ID}'"
                )
            elif str(columns["user_id"]["type"]).upper() != "TEXT":
                raise RuntimeError(
                    f"Unsafe schema: {table}.user_id must be TEXT; found "
                    f"{columns['user_id']['type']!r}"
                )

    @staticmethod
    def _validate_schema(cursor: sqlite3.Cursor) -> None:
        for table in OWNED_TABLES:
            rows = cursor.execute(f"PRAGMA table_info({table})").fetchall()
            column = next((row for row in rows if row["name"] == "user_id"), None)
            if column is None or str(column["type"]).upper() != "TEXT":
                raise RuntimeError(f"Schema validation failed for {table}.user_id")
            if not column["notnull"]:
                raise RuntimeError(f"Schema validation failed: {table}.user_id must be NOT NULL")
        for table in OWNED_TABLES[1:]:
            fk_rows = cursor.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            if not any(row["table"] == "resumes" and row["from"] == "resume_id"
                       and row["to"] == "id" for row in fk_rows):
                raise RuntimeError(f"Schema validation failed: {table}.resume_id foreign key missing")

    def init_db(self) -> None:
        """Create or transactionally migrate the database to the owned-data schema."""
        conn = self.get_connection()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            self._create_tables(cursor)
            self._ensure_user_id_columns(cursor)
            self._validate_schema(cursor)
            cursor.execute(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
                (SCHEMA_VERSION,),
            )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def create_account(self, user_id: str, email: str, password_hash: str) -> None:
        """Create an account; email is an identifier and is not verified by this flow."""
        user_id = self._require_user_id(user_id)
        normalized_email = email.strip().lower()
        if not normalized_email or not password_hash:
            raise ValueError("A valid email and password hash are required.")
        with self.get_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (?, ?, ?)",
                (user_id, normalized_email, password_hash),
            )

    def get_account_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        normalized_email = email.strip().lower()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT id, email, password_hash, created_at FROM users WHERE email = ? COLLATE NOCASE",
                (normalized_email,),
            ).fetchone()
            return dict(row) if row else None

    def get_login_lock(self, email: str, now: float) -> Optional[float]:
        normalized_email = email.strip().lower()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT locked_until FROM auth_login_attempts WHERE email = ? COLLATE NOCASE",
                (normalized_email,),
            ).fetchone()
            if row and row["locked_until"] and row["locked_until"] > now:
                return float(row["locked_until"])
            return None

    def record_login_failure(self, email: str, now: float, window_seconds: int = 900,
                             max_failures: int = 5, lock_seconds: int = 900) -> None:
        """Track failures per normalized account identifier and apply a temporary lock."""
        normalized_email = email.strip().lower()
        conn = self.get_connection()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT failures, window_started_at, locked_until "
                "FROM auth_login_attempts WHERE email = ? COLLATE NOCASE",
                (normalized_email,),
            ).fetchone()
            # Preserve the failure streak after a lock expires so repeated attacks
            # receive progressively longer delays. A successful login clears it.
            previous_lock_expired = bool(
                row and row["locked_until"] and float(row["locked_until"]) <= now
            )
            if row is None or (
                now - float(row["window_started_at"]) >= window_seconds
                and not previous_lock_expired
            ):
                failures = 1
                window_started = now
            else:
                failures = int(row["failures"]) + 1
                window_started = float(row["window_started_at"])
            if failures >= max_failures:
                escalation = min(2 ** (failures - max_failures), 4)
                effective_lock_seconds = max(lock_seconds, 900) * escalation
                locked_until = now + min(effective_lock_seconds, 3600)
            else:
                locked_until = None
            conn.execute("""
                INSERT INTO auth_login_attempts (email, failures, window_started_at, locked_until)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    failures = excluded.failures,
                    window_started_at = excluded.window_started_at,
                    locked_until = excluded.locked_until
            """, (normalized_email, failures, window_started, locked_until))
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def clear_login_failures(self, email: str) -> None:
        with self.get_connection() as conn:
            conn.execute(
                "DELETE FROM auth_login_attempts WHERE email = ? COLLATE NOCASE",
                (email.strip().lower(),),
            )

    @staticmethod
    def _require_user_id(user_id: str) -> str:
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("A non-empty user_id is required for every database operation.")
        return user_id

    @staticmethod
    def _assert_resume_owner(cursor: sqlite3.Cursor, resume_id: Optional[int], user_id: str) -> None:
        if resume_id is None:
            return
        row = cursor.execute(
            "SELECT 1 FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user_id),
        ).fetchone()
        if row is None:
            raise ValueError("Resume does not exist or is not owned by this user.")

    @staticmethod
    def _decode(row: Optional[sqlite3.Row], json_field: str) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        data = dict(row)
        data[json_field] = json.loads(data[json_field])
        return data

    def save_resume(self, user_id: str, filename: str, file_type: str, raw_text: str,
                    candidate_name: str, parsed_data: Dict[str, Any]) -> int:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            cur = conn.execute("""
                INSERT INTO resumes (user_id, filename, file_type, raw_text, candidate_name, parsed_data)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, filename, file_type, raw_text, candidate_name, json.dumps(parsed_data)))
            return int(cur.lastrowid)

    def get_resume(self, user_id: str, resume_id: int) -> Optional[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)
            ).fetchone()
            return self._decode(row, "parsed_data")

    def list_resumes(self, user_id: str) -> List[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            rows = conn.execute("""
                SELECT id, filename, file_type, candidate_name, created_at
                FROM resumes WHERE user_id = ? ORDER BY id DESC
            """, (user_id,)).fetchall()
            return [dict(row) for row in rows]

    def delete_resume_and_associated(self, user_id: str, resume_id: int) -> Dict[str, int]:
        user_id = self._require_user_id(user_id)
        conn = self.get_connection()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.cursor()
            parent = cur.execute(
                "SELECT id FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)
            ).fetchone()
            if parent is None:
                conn.execute("COMMIT")
                return {"resumes_deleted": 0, "matches_deleted": 0,
                        "interviews_deleted": 0, "roadmaps_deleted": 0}

            # ON DELETE SET NULL could otherwise mutate a mismatched user's child row.
            for table in OWNED_TABLES[1:]:
                mismatch = cur.execute(
                    f"SELECT 1 FROM {table} WHERE resume_id = ? AND user_id != ? LIMIT 1",
                    (resume_id, user_id),
                ).fetchone()
                if mismatch:
                    raise RuntimeError(
                        f"Refusing deletion: {table} contains a child row with a different owner."
                    )

            counts = {}
            for table, key in (
                ("job_matches", "matches_deleted"),
                ("interview_sessions", "interviews_deleted"),
                ("career_roadmaps", "roadmaps_deleted"),
            ):
                cur.execute(f"DELETE FROM {table} WHERE resume_id = ? AND user_id = ?",
                            (resume_id, user_id))
                counts[key] = cur.rowcount
            cur.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id))
            counts["resumes_deleted"] = cur.rowcount
            conn.execute("COMMIT")
            return counts
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def delete_resume(self, user_id: str, resume_id: int) -> bool:
        return self.delete_resume_and_associated(user_id, resume_id)["resumes_deleted"] > 0

    def save_job_match(self, user_id: str, resume_id: Optional[int], job_title: str,
                       job_description: str, match_score: float,
                       match_data: Dict[str, Any]) -> int:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            cur = conn.cursor()
            self._assert_resume_owner(cur, resume_id, user_id)
            cur.execute("""
                INSERT INTO job_matches (user_id, resume_id, job_title, job_description, match_score, match_data)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, resume_id, job_title, job_description, match_score, json.dumps(match_data)))
            return int(cur.lastrowid)

    def get_job_match(self, user_id: str, match_id: int) -> Optional[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM job_matches WHERE id = ? AND user_id = ?", (match_id, user_id)
            ).fetchone()
            return self._decode(row, "match_data")

    def list_job_matches(self, user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            rows = conn.execute("""
                SELECT id, resume_id, job_title, match_score, created_at
                FROM job_matches WHERE user_id = ? ORDER BY id DESC LIMIT ?
            """, (user_id, limit)).fetchall()
            return [dict(row) for row in rows]

    def save_interview_session(self, user_id: str, resume_id: Optional[int], target_role: str,
                               session_data: Dict[str, Any], overall_score: float = 0.0) -> int:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            cur = conn.cursor()
            self._assert_resume_owner(cur, resume_id, user_id)
            cur.execute("""
                INSERT INTO interview_sessions (user_id, resume_id, target_role, session_data, overall_score)
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, resume_id, target_role, json.dumps(session_data), overall_score))
            return int(cur.lastrowid)

    def get_interview_session(self, user_id: str, session_id: int) -> Optional[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM interview_sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
            return self._decode(row, "session_data")

    def list_interview_sessions(self, user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            rows = conn.execute("""
                SELECT id, resume_id, target_role, overall_score, created_at
                FROM interview_sessions WHERE user_id = ? ORDER BY id DESC LIMIT ?
            """, (user_id, limit)).fetchall()
            return [dict(row) for row in rows]

    def save_career_roadmap(self, user_id: str, resume_id: Optional[int], target_role: str,
                            timeline_months: int, roadmap_data: Dict[str, Any]) -> int:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            cur = conn.cursor()
            self._assert_resume_owner(cur, resume_id, user_id)
            cur.execute("""
                INSERT INTO career_roadmaps (user_id, resume_id, target_role, timeline_months, roadmap_data)
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, resume_id, target_role, timeline_months, json.dumps(roadmap_data)))
            return int(cur.lastrowid)

    def get_career_roadmap(self, user_id: str, roadmap_id: int) -> Optional[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM career_roadmaps WHERE id = ? AND user_id = ?",
                (roadmap_id, user_id),
            ).fetchone()
            return self._decode(row, "roadmap_data")

    def list_career_roadmaps(self, user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            rows = conn.execute("""
                SELECT id, resume_id, target_role, timeline_months, created_at
                FROM career_roadmaps WHERE user_id = ? ORDER BY id DESC LIMIT ?
            """, (user_id, limit)).fetchall()
            return [dict(row) for row in rows]

    def get_dashboard_stats(self, user_id: str) -> Dict[str, Any]:
        user_id = self._require_user_id(user_id)
        with self.get_connection() as conn:
            resumes_count = conn.execute(
                "SELECT COUNT(*) FROM resumes WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            row = conn.execute(
                "SELECT COUNT(*), AVG(match_score) FROM job_matches WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            matches_count = row[0]
            avg_match_score = round(row[1], 1) if row[1] is not None else 0.0
            row = conn.execute(
                "SELECT COUNT(*), AVG(overall_score) FROM interview_sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            interviews_count = row[0]
            avg_interview_score = round(row[1], 1) if row[1] is not None else 0.0
            roadmaps_count = conn.execute(
                "SELECT COUNT(*) FROM career_roadmaps WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            return {
                "resumes_count": resumes_count,
                "matches_count": matches_count,
                "avg_match_score": avg_match_score,
                "interviews_count": interviews_count,
                "avg_interview_score": avg_interview_score,
                "roadmaps_count": roadmaps_count,
            }
