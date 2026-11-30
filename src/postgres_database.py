"""PostgreSQL repository implementing CareerPilot's persistence interface.

This adapter is intentionally opt-in and is not selected by the Streamlit app
until data migration and end-to-end validation are complete.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from psycopg.rows import dict_row

from src.postgres_storage import PostgresConfig


class PostgresDatabase:
    """PostgreSQL-backed implementation of the Database public interface."""

    def __init__(self, config: Optional[PostgresConfig] = None, connect=None):
        self.config = config or PostgresConfig.from_env()
        if connect is None:
            import psycopg
            connect = psycopg.connect
        self._connect = connect

    def _connection(self):
        return self._connect(self.config.dsn, row_factory=dict_row)

    @staticmethod
    def _require_user_id(user_id: str) -> str:
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("A non-empty user_id is required for every database operation.")
        return user_id

    @staticmethod
    def _json(value: Dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    @staticmethod
    def _decode(row, json_field: str):
        if row is None:
            return None
        result = dict(row)
        value = result.get(json_field)
        if isinstance(value, str):
            result[json_field] = json.loads(value)
        return result

    def create_account(self, user_id: str, email: str, password_hash: str) -> None:
        user_id = self._require_user_id(user_id)
        normalized = email.strip().lower()
        if not normalized or not password_hash:
            raise ValueError("A valid email and password hash are required.")
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s)",
                (user_id, normalized, password_hash),
            )

    def get_account_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, email, password_hash, created_at FROM users WHERE email = %s",
                (email.strip().lower(),),
            ).fetchone()
            return dict(row) if row else None

    def get_login_lock(self, email: str, now: float) -> Optional[float]:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT locked_until FROM auth_login_attempts WHERE email = %s",
                (email.strip().lower(),),
            ).fetchone()
            if row and row["locked_until"] and row["locked_until"] > now:
                return float(row["locked_until"])
            return None

    def record_login_failure(self, email: str, now: float, window_seconds: int = 900,
                             max_failures: int = 5, lock_seconds: int = 900) -> None:
        normalized = email.strip().lower()
        with self._connection() as conn:
            with conn.transaction():
                # A row-level lock cannot protect an email that has no row yet.
                # Serialize all attempts for this email before reading/inserting.
                # Hash collisions only serialize unrelated emails; they do not
                # weaken correctness. The transaction-scoped lock is released
                # automatically on commit or rollback.
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (normalized,),
                )
                row = conn.execute(
                    "SELECT failures, window_started_at, locked_until "
                    "FROM auth_login_attempts WHERE email = %s FOR UPDATE",
                    (normalized,),
                ).fetchone()
                expired_lock = bool(row and row["locked_until"] and row["locked_until"] <= now)
                if row is None or (now - float(row["window_started_at"]) >= window_seconds
                                   and not expired_lock):
                    failures, started = 1, now
                else:
                    failures, started = int(row["failures"]) + 1, float(row["window_started_at"])
                if failures >= max_failures:
                    escalation = min(2 ** (failures - max_failures), 4)
                    locked_until = now + min(max(lock_seconds, 900) * escalation, 3600)
                else:
                    locked_until = None
                conn.execute(
                    """INSERT INTO auth_login_attempts
                       (email, failures, window_started_at, locked_until)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (email) DO UPDATE SET
                         failures = EXCLUDED.failures,
                         window_started_at = EXCLUDED.window_started_at,
                         locked_until = EXCLUDED.locked_until""",
                    (normalized, failures, started, locked_until),
                )

    def clear_login_failures(self, email: str) -> None:
        with self._connection() as conn:
            conn.execute("DELETE FROM auth_login_attempts WHERE email = %s",
                         (email.strip().lower(),))

    def save_resume(self, user_id: str, filename: str, file_type: str, raw_text: str,
                    candidate_name: str, parsed_data: Dict[str, Any]) -> int:
        with self._connection() as conn:
            row = conn.execute(
                """INSERT INTO resumes
                   (user_id, filename, file_type, raw_text, candidate_name, parsed_data)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb) RETURNING id""",
                (self._require_user_id(user_id), filename, file_type, raw_text,
                 candidate_name, self._json(parsed_data)),
            ).fetchone()
            return int(row["id"])

    def get_resume(self, user_id: str, resume_id: int):
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM resumes WHERE id=%s AND user_id=%s",
                               (resume_id, self._require_user_id(user_id))).fetchone()
            return self._decode(row, "parsed_data")

    def list_resumes(self, user_id: str) -> List[Dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT id, filename, file_type, candidate_name, created_at
                   FROM resumes WHERE user_id=%s ORDER BY id DESC""",
                (self._require_user_id(user_id),),
            ).fetchall()
            return [dict(row) for row in rows]

    def delete_resume_and_associated(self, user_id: str, resume_id: int) -> Dict[str, int]:
        owner = self._require_user_id(user_id)
        counts = {"resumes_deleted": 0, "matches_deleted": 0,
                  "interviews_deleted": 0, "roadmaps_deleted": 0}
        child_tables = (("job_matches", "matches_deleted"),
                        ("interview_sessions", "interviews_deleted"),
                        ("career_roadmaps", "roadmaps_deleted"))
        with self._connection() as conn:
            with conn.transaction():
                parent = conn.execute(
                    "SELECT id FROM resumes WHERE id=%s AND user_id=%s FOR UPDATE",
                    (resume_id, owner),
                ).fetchone()
                if parent is None:
                    return counts
                for table, key in child_tables:
                    result = conn.execute(
                        f"DELETE FROM {table} WHERE resume_id=%s AND user_id=%s",
                        (resume_id, owner),
                    )
                    counts[key] = result.rowcount
                result = conn.execute(
                    "DELETE FROM resumes WHERE id=%s AND user_id=%s", (resume_id, owner)
                )
                counts["resumes_deleted"] = result.rowcount
        return counts

    def delete_resume(self, user_id: str, resume_id: int) -> bool:
        return self.delete_resume_and_associated(user_id, resume_id)["resumes_deleted"] > 0

    def _assert_resume_owner(self, conn, resume_id: Optional[int], user_id: str) -> None:
        if resume_id is None:
            return
        row = conn.execute("SELECT 1 FROM resumes WHERE id=%s AND user_id=%s",
                           (resume_id, user_id)).fetchone()
        if row is None:
            raise ValueError("Resume does not exist or is not owned by this user.")

    def save_job_match(self, user_id: str, resume_id: Optional[int], job_title: str,
                       job_description: str, match_score: float,
                       match_data: Dict[str, Any]) -> int:
        owner = self._require_user_id(user_id)
        with self._connection() as conn:
            self._assert_resume_owner(conn, resume_id, owner)
            row = conn.execute(
                """INSERT INTO job_matches
                   (user_id,resume_id,job_title,job_description,match_score,match_data)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb) RETURNING id""",
                (owner, resume_id, job_title, job_description, match_score, self._json(match_data)),
            ).fetchone()
            return int(row["id"])

    def get_job_match(self, user_id: str, match_id: int):
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM job_matches WHERE id=%s AND user_id=%s",
                               (match_id, self._require_user_id(user_id))).fetchone()
            return self._decode(row, "match_data")

    def list_job_matches(self, user_id: str, limit: int = 20):
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT id,resume_id,job_title,match_score,created_at FROM job_matches
                   WHERE user_id=%s ORDER BY id DESC LIMIT %s""",
                (self._require_user_id(user_id), limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def save_interview_session(self, user_id: str, resume_id: Optional[int], target_role: str,
                               session_data: Dict[str, Any], overall_score: float = 0.0) -> int:
        owner = self._require_user_id(user_id)
        with self._connection() as conn:
            self._assert_resume_owner(conn, resume_id, owner)
            row = conn.execute(
                """INSERT INTO interview_sessions
                   (user_id,resume_id,target_role,session_data,overall_score)
                   VALUES (%s,%s,%s,%s::jsonb,%s) RETURNING id""",
                (owner, resume_id, target_role, self._json(session_data), overall_score),
            ).fetchone()
            return int(row["id"])

    def get_interview_session(self, user_id: str, session_id: int):
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM interview_sessions WHERE id=%s AND user_id=%s",
                               (session_id, self._require_user_id(user_id))).fetchone()
            return self._decode(row, "session_data")

    def list_interview_sessions(self, user_id: str, limit: int = 20):
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT id,resume_id,target_role,overall_score,created_at
                   FROM interview_sessions WHERE user_id=%s ORDER BY id DESC LIMIT %s""",
                (self._require_user_id(user_id), limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def save_career_roadmap(self, user_id: str, resume_id: Optional[int], target_role: str,
                            timeline_months: int, roadmap_data: Dict[str, Any]) -> int:
        owner = self._require_user_id(user_id)
        with self._connection() as conn:
            self._assert_resume_owner(conn, resume_id, owner)
            row = conn.execute(
                """INSERT INTO career_roadmaps
                   (user_id,resume_id,target_role,timeline_months,roadmap_data)
                   VALUES (%s,%s,%s,%s,%s::jsonb) RETURNING id""",
                (owner, resume_id, target_role, timeline_months, self._json(roadmap_data)),
            ).fetchone()
            return int(row["id"])

    def get_career_roadmap(self, user_id: str, roadmap_id: int):
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM career_roadmaps WHERE id=%s AND user_id=%s",
                               (roadmap_id, self._require_user_id(user_id))).fetchone()
            return self._decode(row, "roadmap_data")

    def list_career_roadmaps(self, user_id: str, limit: int = 20):
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT id,resume_id,target_role,timeline_months,created_at
                   FROM career_roadmaps WHERE user_id=%s ORDER BY id DESC LIMIT %s""",
                (self._require_user_id(user_id), limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_dashboard_stats(self, user_id: str) -> Dict[str, Any]:
        owner = self._require_user_id(user_id)
        with self._connection() as conn:
            resumes = conn.execute("SELECT COUNT(*) AS n FROM resumes WHERE user_id=%s",
                                   (owner,)).fetchone()["n"]
            matches = conn.execute(
                "SELECT COUNT(*) AS n, AVG(match_score) AS avg FROM job_matches WHERE user_id=%s",
                (owner,),
            ).fetchone()
            interviews = conn.execute(
                "SELECT COUNT(*) AS n, AVG(overall_score) AS avg FROM interview_sessions WHERE user_id=%s",
                (owner,),
            ).fetchone()
            roadmaps = conn.execute("SELECT COUNT(*) AS n FROM career_roadmaps WHERE user_id=%s",
                                    (owner,)).fetchone()["n"]
            return {
                "resumes_count": resumes,
                "matches_count": matches["n"],
                "avg_match_score": round(matches["avg"], 1) if matches["avg"] is not None else 0.0,
                "interviews_count": interviews["n"],
                "avg_interview_score": round(interviews["avg"], 1) if interviews["avg"] is not None else 0.0,
                "roadmaps_count": roadmaps,
            }
