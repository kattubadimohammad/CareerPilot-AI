import os
import sqlite3

import pytest

from scripts.backup_database import backup_database


def test_backup_creates_integrity_checked_copy(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO records (value) VALUES ('private record')")

    backup = backup_database(source, tmp_path / "backup.db")

    assert backup.exists()
    if os.name != "nt":
        assert backup.stat().st_mode & 0o077 == 0
    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT value FROM records").fetchone()[0] == "private record"


def test_backup_refuses_to_overwrite(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "backup.db"
    sqlite3.connect(source).close()
    destination.write_text("keep this", encoding="utf-8")

    with pytest.raises(FileExistsError):
        backup_database(source, destination)

    assert destination.read_text(encoding="utf-8") == "keep this"


def test_backup_requires_existing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "missing.db", tmp_path / "backup.db")


def test_backup_destination_must_differ_from_source(tmp_path):
    source = tmp_path / "source.db"
    sqlite3.connect(source).close()

    with pytest.raises(ValueError):
        backup_database(source, source)
