"""Hosted PostgreSQL connection and migration foundation for SEC-06.

This module is intentionally not wired into the Streamlit app yet. The current
application persistence layer is SQLite-specific; switching it safely requires
a separate, tested repository/adapter implementation before authentication can
use a hosted database.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "postgresql"
MIGRATION_LOCK_ID = 734_201_106


@dataclass(frozen=True)
class PostgresConfig:
    """Validated PostgreSQL connection settings without exposing credentials."""

    dsn: str

    @classmethod
    def from_env(cls, environ=None) -> "PostgresConfig":
        env = os.environ if environ is None else environ
        raw = str(env.get("CAREERPILOT_DATABASE_URL", "")).strip()
        if not raw:
            raise ValueError("CAREERPILOT_DATABASE_URL is not configured.")

        parsed = urlsplit(raw)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise ValueError("CAREERPILOT_DATABASE_URL must use PostgreSQL.")
        if not parsed.hostname or not parsed.path.strip("/"):
            raise ValueError("CAREERPILOT_DATABASE_URL must include a host and database name.")

        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        if query.get("sslmode", "").lower() in {"disable", "allow", "prefer"}:
            raise ValueError("PostgreSQL SSL mode must require TLS.")
        if "sslmode" not in query:
            query["sslmode"] = "require"
        safe_dsn = urlunsplit((
            parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment
        ))
        return cls(dsn=safe_dsn)

    def __repr__(self) -> str:
        return "PostgresConfig(dsn='<redacted>')"


def discover_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[Path]:
    """Return ordered SQL migration files; reject duplicate version prefixes."""
    paths = sorted(migrations_dir.glob("[0-9][0-9][0-9]_*.sql"))
    versions = [path.name.split("_", 1)[0] for path in paths]
    if len(versions) != len(set(versions)):
        raise ValueError("Duplicate PostgreSQL migration version detected.")
    return paths


def apply_postgres_migrations(config: PostgresConfig, connect=None) -> list[str]:
    """Apply unapplied migrations atomically while holding a database advisory lock.

    The connect parameter is injectable for tests. Production callers should
    omit it; psycopg is imported lazily so SQLite-only users need no connection.
    """
    if connect is None:
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install psycopg to use hosted PostgreSQL storage.") from exc
        connect = psycopg.connect

    applied: list[str] = []
    with connect(config.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_ID,))
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS careerpilot_schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("SELECT version FROM careerpilot_schema_migrations")
                completed = {row[0] for row in cur.fetchall()}
                for migration in discover_migrations():
                    version = migration.name.split("_", 1)[0]
                    if version in completed:
                        continue
                    sql = migration.read_text(encoding="utf-8")
                    with conn.transaction():
                        cur.execute(sql)
                        cur.execute(
                            "INSERT INTO careerpilot_schema_migrations (version) VALUES (%s)",
                            (version,),
                        )
                    applied.append(migration.name)
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_ID,))
    return applied
