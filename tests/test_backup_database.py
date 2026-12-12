
import csv
import os
import sqlite3
import subprocess

import pytest

from scripts.backup_database import backup_database


def test_backup_creates_integrity_checked_copy(tmp_path):
    source = tmp_path / "source.db"

    with sqlite3.connect(source) as conn:
        conn.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT)"
        )
        conn.execute(
            "INSERT INTO records (value) VALUES ('private record')"
        )

    backup = backup_database(source, tmp_path / "backup.db")

    assert backup.exists()

    if os.name == "nt":
        user_result = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            check=True,
        )

        rows = list(csv.reader(user_result.stdout.splitlines()))
        assert rows and len(rows[0]) >= 2

        user_name = rows[0][0].strip().upper()

        acl_result = subprocess.run(
            ["icacls", str(backup)],
            capture_output=True,
            text=True,
            check=True,
        )

        actual_permissions = {}

        for line in acl_result.stdout.splitlines():
            line = line.strip()

            # icacls prefixes the first ACL entry with the file path.
            if line.upper().startswith(str(backup).upper()):
                line = line[len(str(backup)):].strip()

            if ":(" not in line:
                continue

            principal, permission = line.rsplit(":(", 1)
            permission = permission.split(")", 1)[0].strip().upper()

            actual_permissions[principal.strip().upper()] = permission

        expected_permissions = {
            user_name: "F",
            "NT AUTHORITY\\SYSTEM": "F",
            "BUILTIN\\ADMINISTRATORS": "F",
        }

        assert actual_permissions == expected_permissions, (
            f"Unexpected backup ACL: {actual_permissions}"
        )

    else:
        assert backup.stat().st_mode & 0o077 == 0

    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert (
            conn.execute("SELECT value FROM records").fetchone()[0]
            == "private record"
        )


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
