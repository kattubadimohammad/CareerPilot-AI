"""SEC-06 tests for PostgreSQL configuration and migration discovery."""
import pytest

from src.postgres_storage import PostgresConfig, discover_migrations


def test_postgres_config_requires_database_url():
    with pytest.raises(ValueError, match="not configured"):
        PostgresConfig.from_env({})


def test_postgres_config_accepts_postgres_and_defaults_tls():
    config = PostgresConfig.from_env({
        "CAREERPILOT_DATABASE_URL": "postgresql://careerpilot:secret@db.example.com/app"
    })
    assert "sslmode=require" in config.dsn
    assert "secret" in config.dsn
    assert repr(config) == "PostgresConfig(dsn='<redacted>')"


@pytest.mark.parametrize("dsn", [
    "sqlite:///careerpilot.db",
    "mysql://user:pass@db.example.com/app",
    "postgresql:///missing-host",
    "postgresql://db.example.com/",
])
def test_postgres_config_rejects_invalid_database_urls(dsn):
    with pytest.raises(ValueError):
        PostgresConfig.from_env({"CAREERPILOT_DATABASE_URL": dsn})


@pytest.mark.parametrize("sslmode", ["disable", "allow", "prefer"])
def test_postgres_config_rejects_weak_tls_modes(sslmode):
    dsn = f"postgresql://user:pass@db.example.com/app?sslmode={sslmode}"
    with pytest.raises(ValueError, match="TLS"):
        PostgresConfig.from_env({"CAREERPILOT_DATABASE_URL": dsn})


def test_migrations_are_ordered_and_versioned(tmp_path):
    (tmp_path / "002_second.sql").write_text("SELECT 2;", encoding="utf-8")
    (tmp_path / "001_first.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "README.md").write_text("ignored", encoding="utf-8")
    assert [p.name for p in discover_migrations(tmp_path)] == [
        "001_first.sql", "002_second.sql"
    ]


def test_duplicate_migration_versions_are_rejected(tmp_path):
    (tmp_path / "001_first.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "001_duplicate.sql").write_text("SELECT 2;", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        discover_migrations(tmp_path)
