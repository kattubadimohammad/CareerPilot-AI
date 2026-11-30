"""Explicit, fail-closed database backend construction."""
from pathlib import Path
from typing import Callable, Optional

from src.database import Database
from src.postgres_database import PostgresDatabase
from src.postgres_storage import PostgresConfig


def create_database(
    storage_backend: str,
    db_path: str = "",
    database_url: str = "",
    postgres_connect: Optional[Callable] = None,
):
    """Create the selected repository; never silently fall back across backends."""
    backend = str(storage_backend or "").strip().lower()
    if backend == "sqlite":
        return Database(Path(db_path) if db_path else None)
    if backend == "postgresql":
        config = PostgresConfig.from_env({"CAREERPILOT_DATABASE_URL": database_url})
        return PostgresDatabase(config=config, connect=postgres_connect)
    raise ValueError("Storage backend must be 'sqlite' or 'postgresql'.")
