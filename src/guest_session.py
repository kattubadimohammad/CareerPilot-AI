"""Stable temporary storage paths for anonymous demo sessions."""
from pathlib import Path
import tempfile
import uuid


def guest_session_database_path(token: object, root: Path | None = None) -> str:
    """Return a stable per-token SQLite path, rejecting unsafe session identifiers."""
    try:
        session_id = str(uuid.UUID(str(token)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid guest session token.") from exc

    base = Path(root) if root is not None else Path(tempfile.gettempdir()) / "careerpilot_guest_sessions"
    session_dir = base / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    return str(session_dir / "careerpilot_guest.db")
