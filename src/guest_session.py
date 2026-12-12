"""Stable, private temporary storage for anonymous demo sessions."""
from pathlib import Path
import os
import shutil
import tempfile
import time
import uuid

GUEST_SESSION_TTL_SECONDS = 7 * 24 * 60 * 60


def cleanup_expired_guest_sessions(
    root: Path,
    *,
    now: float | None = None,
    ttl_seconds: int = GUEST_SESSION_TTL_SECONDS,
) -> int:
    """Remove UUID-named guest directories inactive beyond the configured TTL."""
    if root.is_symlink():
        raise ValueError("Guest session storage root must not be a symlink.")
    if not root.exists():
        return 0
    if not root.is_dir():
        raise ValueError("Guest session storage root must be a directory.")

    current_time = time.time() if now is None else now
    removed = 0
    for session_dir in root.iterdir():
        if session_dir.is_symlink() or not session_dir.is_dir():
            continue
        try:
            uuid.UUID(session_dir.name)
        except ValueError:
            continue

        activity_file = session_dir / ".last_accessed"
        database_file = session_dir / "careerpilot_guest.db"
        timestamps = [
            path.stat().st_mtime
            for path in (activity_file, database_file)
            if path.exists() and path.is_file()
        ]
        last_activity = max(timestamps, default=session_dir.stat().st_mtime)
        if current_time - last_activity > ttl_seconds:
            shutil.rmtree(session_dir)
            removed += 1
    return removed


def guest_session_database_path(token: object, root: Path | None = None) -> str:
    """Return a stable per-token SQLite path and refresh its inactivity marker."""
    try:
        session_id = str(uuid.UUID(str(token)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid guest session token.") from exc

    base = Path(root) if root is not None else Path(tempfile.gettempdir()) / "careerpilot_guest_sessions"
    if base.is_symlink():
        raise ValueError("Guest session storage root must not be a symlink.")
    base.mkdir(parents=True, exist_ok=True)
    if base.is_symlink() or not base.is_dir():
        raise ValueError("Guest session storage root must be a real directory.")
    if os.name != "nt":
        base.chmod(0o700)

    cleanup_expired_guest_sessions(base)
    session_dir = base / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    if session_dir.is_symlink() or not session_dir.is_dir():
        raise ValueError("Guest session directory must be a real directory.")
    if os.name != "nt":
        session_dir.chmod(0o700)

    activity_file = session_dir / ".last_accessed"
    activity_file.touch()
    if os.name != "nt":
        activity_file.chmod(0o600)

    return str(session_dir / "careerpilot_guest.db")
