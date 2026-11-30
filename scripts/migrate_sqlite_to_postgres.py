"""One-time, fail-closed SQLite to PostgreSQL data migration.

The source is opened read-only. The destination must be empty. All destination
writes and the completion marker are committed in one PostgreSQL transaction.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

from src.postgres_storage import PostgresConfig

TABLE_COLUMNS = {
    "users": ("id", "email", "password_hash", "created_at"),
    "auth_login_attempts": ("email", "failures", "window_started_at", "locked_until"),
    "resumes": ("id", "user_id", "filename", "file_type", "raw_text",
                "candidate_name", "parsed_data", "created_at"),
    "job_matches": ("id", "user_id", "resume_id", "job_title", "job_description",
                    "match_score", "match_data", "created_at"),
    "interview_sessions": ("id", "user_id", "resume_id", "target_role",
                           "session_data", "overall_score", "created_at"),
    "career_roadmaps": ("id", "user_id", "resume_id", "target_role",
                        "timeline_months", "roadmap_data", "created_at"),
}
JSON_COLUMNS = {
    "resumes": {"parsed_data"},
    "job_matches": {"match_data"},
    "interview_sessions": {"session_data"},
    "career_roadmaps": {"roadmap_data"},
}
ID_TABLES = ("resumes", "job_matches", "interview_sessions", "career_roadmaps")
MIGRATION_KEY = "sqlite_to_postgresql_v1"
BATCH_SIZE = 500


class MigrationError(RuntimeError):
    """Raised when migration preconditions or validation fail."""


def _strict_json_text(value: Any, table: str, column: str) -> str:
    if not isinstance(value, str):
        raise MigrationError(f"{table}.{column} must contain JSON text.")
    try:
        parsed = json.loads(value, parse_constant=lambda token: (_ for _ in ()).throw(
            ValueError(f"Invalid JSON constant: {token}")
        ))
        return json.dumps(parsed, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise MigrationError(f"Invalid JSON in {table}.{column}; migration aborted.") from exc


def _open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise MigrationError("SQLite source database does not exist.")
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("BEGIN")
    return conn


def _validate_source(conn: sqlite3.Connection) -> dict[str, int]:
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise MigrationError("SQLite integrity_check failed; source was not migrated.")
    foreign_key_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        raise MigrationError("SQLite foreign_key_check failed; source was not migrated.")

    counts: dict[str, int] = {}
    for table, expected_columns in TABLE_COLUMNS.items():
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            raise MigrationError(f"Required SQLite table is missing: {table}.")
        actual = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        missing = set(expected_columns) - actual
        if missing:
            raise MigrationError(f"SQLite table {table} is missing required columns.")
        counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    for table in ID_TABLES:
        invalid_owner = conn.execute(
            f"SELECT 1 FROM {table} WHERE user_id IS NULL OR TRIM(user_id) = '' LIMIT 1"
        ).fetchone()
        if invalid_owner:
            raise MigrationError(f"{table} contains a record without an owner.")
    return counts


def _prepare_row(table: str, row: sqlite3.Row) -> tuple:
    values = []
    for column in TABLE_COLUMNS[table]:
        value = row[column]
        if column in JSON_COLUMNS.get(table, set()):
            value = _strict_json_text(value, table, column)
        values.append(value)
    return tuple(values)


def _insert_sql(table: str) -> str:
    columns = TABLE_COLUMNS[table]
    placeholders = ["%s::jsonb" if column in JSON_COLUMNS.get(table, set()) else "%s"
                    for column in columns]
    return (
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(placeholders)})"
    )


def migrate_sqlite_to_postgres(sqlite_path: str | Path, config: PostgresConfig,
                               connect=None, batch_size: int = BATCH_SIZE) -> dict[str, Any]:
    """Copy a validated SQLite snapshot into an empty PostgreSQL database.

    The source file is never modified. The destination is all-or-nothing. The
    operation refuses to run if any target data table already contains rows or
    if this migration's completion marker exists.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive.")
    if connect is None:
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install psycopg to run the PostgreSQL migration.") from exc
        connect = psycopg.connect

    source = _open_sqlite_readonly(Path(sqlite_path))
    try:
        expected_counts = _validate_source(source)
        source_path = str(Path(sqlite_path).expanduser().resolve())
        copied: dict[str, int] = {}

        with connect(config.dsn, row_factory=dict_row) as target:
            with target.transaction():
                target.execute("""
                    CREATE TABLE IF NOT EXISTS careerpilot_data_migrations (
                        migration_key TEXT PRIMARY KEY,
                        source_path TEXT NOT NULL,
                        completed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        row_counts JSONB NOT NULL
                    )
                """)
                marker = target.execute(
                    "SELECT 1 FROM careerpilot_data_migrations WHERE migration_key=%s",
                    (MIGRATION_KEY,),
                ).fetchone()
                if marker:
                    raise MigrationError("This SQLite-to-PostgreSQL migration was already completed.")

                for table in TABLE_COLUMNS:
                    count = target.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                    if count:
                        raise MigrationError(
                            f"Destination table {table} is not empty; refusing to mix datasets."
                        )

                for table, columns in TABLE_COLUMNS.items():
                    cursor = source.execute(
                        f"SELECT {', '.join(columns)} FROM {table} ORDER BY "
                        f"{'email' if table == 'auth_login_attempts' else 'id'}"
                    )
                    insert_sql = _insert_sql(table)
                    copied[table] = 0
                    while True:
                        rows = cursor.fetchmany(batch_size)
                        if not rows:
                            break
                        prepared = [_prepare_row(table, row) for row in rows]
                        with target.cursor() as target_cursor:
                            target_cursor.executemany(insert_sql, prepared)
                        copied[table] += len(prepared)

                    if copied[table] != expected_counts[table]:
                        raise MigrationError(f"Row count mismatch while copying {table}.")

                # Explicitly copied identity values must advance future inserts.
                for table in ID_TABLES:
                    target.execute(
                        f"""SELECT setval(
                            pg_get_serial_sequence('{table}', 'id'),
                            COALESCE((SELECT MAX(id) FROM {table}), 1),
                            EXISTS(SELECT 1 FROM {table})
                        )"""
                    )

                actual_counts = {
                    table: int(target.execute(
                        f"SELECT COUNT(*) AS n FROM {table}"
                    ).fetchone()["n"])
                    for table in TABLE_COLUMNS
                }
                if actual_counts != expected_counts or copied != expected_counts:
                    raise MigrationError("Destination row-count validation failed; transaction rolled back.")

                target.execute(
                    """INSERT INTO careerpilot_data_migrations
                       (migration_key, source_path, row_counts)
                       VALUES (%s, %s, %s::jsonb)""",
                    (MIGRATION_KEY, source_path,
                     json.dumps(actual_counts, sort_keys=True)),
                )

        return {"status": "completed", "row_counts": copied,
                "source_integrity": "ok", "destination_counts": actual_counts}
    finally:
        source.rollback()
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", required=True, help="Path to the SQLite database file")
    args = parser.parse_args()
    config = PostgresConfig.from_env()
    result = migrate_sqlite_to_postgres(args.sqlite, config)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
