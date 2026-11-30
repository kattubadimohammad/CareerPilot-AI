"""Create a consistent SQLite backup of CareerPilot AI's database.

Usage:
    python scripts/backup_database.py [destination]

The source is CAREERPILOT_DB_PATH or data/careerpilot.db. The backup uses
SQLite's online backup API, verifies integrity, and refuses to overwrite files.
"""
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("CAREERPILOT_DB_PATH", ROOT / "data" / "careerpilot.db"))
DEFAULT_DESTINATION = ROOT / "backups"


def backup_database(source: Path = SOURCE, destination: Path | None = None) -> Path:
    source = Path(source).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Database file not found: {source}")

    if destination is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = DEFAULT_DESTINATION / f"careerpilot-{stamp}.db"
    destination = Path(destination).expanduser().resolve()
    if source == destination:
        raise ValueError("Backup destination must differ from the source database.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {destination}")

    source_uri = f"file:{source.as_posix()}?mode=ro"
    try:
        with sqlite3.connect(source_uri, uri=True, timeout=30) as src:
            with sqlite3.connect(destination, timeout=30) as dst:
                src.backup(dst)
                result = dst.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise RuntimeError(f"Backup integrity check failed: {result}")
        try:
            destination.chmod(0o600)
        except OSError:
            # File permissions may not be supported on every host.
            pass
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    try:
        target = Path(sys.argv[1]) if len(sys.argv) > 1 else None
        print(backup_database(destination=target))
    except Exception as exc:
        print(f"Backup failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
