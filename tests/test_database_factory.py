"""Tests for explicit SQLite/PostgreSQL backend selection."""
import pytest

from src.database import Database
from src.database_factory import create_database
from src.postgres_database import PostgresDatabase


def test_sqlite_is_default_and_accepts_explicit_path(tmp_path):
    path = tmp_path / "careerpilot.db"
    db = create_database("sqlite", str(path))
    assert isinstance(db, Database)
    assert path.exists()


def test_postgresql_backend_requires_valid_connection_url():
    with pytest.raises(ValueError, match="CAREERPILOT_DATABASE_URL"):
        create_database("postgresql", database_url="")


def test_postgresql_backend_constructs_adapter_without_connecting():
    db = create_database(
        "postgresql",
        database_url="postgresql://user:secret@db.example.com/careerpilot",
        postgres_connect=lambda *args, **kwargs: None,
    )
    assert isinstance(db, PostgresDatabase)


@pytest.mark.parametrize("backend", ["", "mysql", "Postgres", "sqlite3"])
def test_unknown_backend_fails_closed(backend):
    with pytest.raises(ValueError, match="Storage backend"):
        create_database(backend)
