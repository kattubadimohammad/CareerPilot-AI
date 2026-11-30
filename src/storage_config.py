"""Fail-closed readiness checks for enabling account authentication."""


_TRUTHY = {"1", "true", "yes", "on"}


def _enabled(value: object) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def authentication_storage_readiness(
    auth_requested: object,
    database_path: object,
    durable_storage_acknowledged: object,
) -> tuple[bool, str]:
    """Require explicit database path and operator durability acknowledgement.

    This is a configuration guard, not proof that the underlying volume is durable.
    Operators must verify the mounted storage and recovery process independently.
    """
    if not _enabled(auth_requested):
        return False, "Authentication is disabled."
    if not isinstance(database_path, str) or not database_path.strip():
        return False, (
            "Authentication was requested but remains disabled: set "
            "CAREERPILOT_DB_PATH to an explicitly configured database location."
        )
    if not _enabled(durable_storage_acknowledged):
        return False, (
            "Authentication was requested but remains disabled: explicitly set "
            "CAREERPILOT_STORAGE_DURABLE=true only after verifying durable storage "
            "and a tested backup/restore process."
        )
    return True, "Storage readiness was explicitly acknowledged by the operator."
