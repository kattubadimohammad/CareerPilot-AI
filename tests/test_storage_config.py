"""Tests for fail-closed authentication storage configuration."""

from src.storage_config import authentication_storage_readiness


def test_authentication_disabled_by_default():
    enabled, message = authentication_storage_readiness("false", "", "false")
    assert enabled is False
    assert "disabled" in message.lower()


def test_authentication_requires_explicit_database_path():
    enabled, message = authentication_storage_readiness("true", "", "true")
    assert enabled is False
    assert "CAREERPILOT_DB_PATH" in message


def test_authentication_requires_durability_acknowledgement():
    enabled, message = authentication_storage_readiness(
        "true", "/mnt/persistent/careerpilot.db", "false"
    )
    assert enabled is False
    assert "CAREERPILOT_STORAGE_DURABLE=true" in message


def test_authentication_can_be_enabled_after_operator_acknowledgement():
    enabled, message = authentication_storage_readiness(
        "true", "/mnt/persistent/careerpilot.db", "true"
    )
    assert enabled is True
    assert "acknowledged" in message


def test_truthy_values_are_case_insensitive():
    enabled, _ = authentication_storage_readiness(
        " YES ", "/mnt/persistent/careerpilot.db", "On"
    )
    assert enabled is True


def test_storage_gate_does_not_treat_whitespace_path_as_configured():
    enabled, message = authentication_storage_readiness("true", "  ", "true")
    assert enabled is False
    assert "CAREERPILOT_DB_PATH" in message
