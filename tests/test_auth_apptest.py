"""Streamlit UI integration tests for authenticated mode."""
from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_authentication_gate_registers_and_logs_in(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "auth_ui.db"))

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Welcome to CareerPilot AI" in title.value for title in at.title)

    at.text_input(key="auth_register_email").set_value("test@example.com")
    at.text_input(key="auth_register_password").set_value("Correct-Horse-12!")
    at.text_input(key="auth_register_confirm").set_value("Correct-Horse-12!")
    at.button(key="").run() if False else None
    register = next(button for button in at.button if button.label == "Create account")
    register.click().run()
    assert not at.exception
    assert any("Account created" in item.value for item in at.success)

    at.text_input(key="auth_login_email").set_value("test@example.com")
    at.text_input(key="auth_login_password").set_value("Correct-Horse-12!")
    login = next(button for button in at.button if button.label == "Sign in")
    login.click().run()
    assert not at.exception
    assert at.session_state["authenticated_user_id"]
    assert at.session_state["authenticated_email"] == "test@example.com"
    assert at.session_state["visitor_id"] == at.session_state["authenticated_user_id"]
