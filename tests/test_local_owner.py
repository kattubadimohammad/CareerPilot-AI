"""Tests for the loopback-only stable local owner identity."""
import pytest

from src.local_owner import LOCAL_OWNER_ID, resolve_visitor_id


@pytest.mark.parametrize("address", ["127.0.0.1", "localhost", "::1", "[::1]"])
def test_local_owner_mode_uses_stable_identity_on_loopback(address):
    assert resolve_visitor_id("true", address, "old-session-id") == LOCAL_OWNER_ID
    assert resolve_visitor_id("true", address, None) == LOCAL_OWNER_ID


@pytest.mark.parametrize("address", ["", "0.0.0.0", "192.168.1.10", "careerpilot-ai.streamlit.app"])
def test_local_owner_mode_fails_closed_off_loopback(address):
    with pytest.raises(ValueError, match="loopback"):
        resolve_visitor_id("true", address)


def test_guest_mode_preserves_existing_session_identity():
    assert resolve_visitor_id("false", "0.0.0.0", "existing-session") == "existing-session"


def test_guest_mode_generates_a_new_uuid_when_missing():
    first = resolve_visitor_id("false", "", None)
    second = resolve_visitor_id("false", "", None)
    assert first != second
    assert len(first) == 36
