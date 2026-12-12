"""Safe opt-in identity for a private, loopback-only personal workspace."""
from __future__ import annotations

import uuid


LOCAL_OWNER_ID = "careerpilot-local-owner-v1"
_TRUTHY = {"1", "true", "yes", "on"}
_LOOPBACK_ADDRESSES = {"127.0.0.1", "localhost", "::1", "[::1]"}


def resolve_visitor_id(
    local_owner_mode_requested: object,
    server_address: object,
    existing_visitor_id: object = None,
) -> str:
    """Use one stable owner only when explicitly enabled on a loopback server.

    Public/shared deployments must leave local-owner mode disabled and retain
    per-browser-session UUID isolation.
    """
    enabled = str(local_owner_mode_requested or "").strip().lower() in _TRUTHY
    if enabled:
        address = str(server_address or "").strip().lower()
        if address not in _LOOPBACK_ADDRESSES:
            raise ValueError(
                "Local owner mode is allowed only when Streamlit binds to a loopback address."
            )
        return LOCAL_OWNER_ID
    if isinstance(existing_visitor_id, str) and existing_visitor_id.strip():
        return existing_visitor_id
    return str(uuid.uuid4())
