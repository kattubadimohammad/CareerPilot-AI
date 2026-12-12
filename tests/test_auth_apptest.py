"""Streamlit UI integration tests for authenticated mode."""
from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_authentication_gate_registers_and_logs_in(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "auth_ui.db"))
    monkeypatch.setenv("CAREERPILOT_STORAGE_DURABLE", "true")

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Welcome to CareerPilot AI" in title.value for title in at.title)

    at.text_input(key="auth_register_email").set_value("test@example.com")
    at.text_input(key="auth_register_password").set_value("Correct-Horse-12!")
    at.text_input(key="auth_register_confirm").set_value("Correct-Horse-12!")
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


def test_sign_out_clears_private_session_context(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "logout_ui.db"))
    monkeypatch.setenv("CAREERPILOT_STORAGE_DURABLE", "true")

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    at.text_input(key="auth_register_email").set_value("logout@example.com")
    at.text_input(key="auth_register_password").set_value("Correct-Horse-12!")
    at.text_input(key="auth_register_confirm").set_value("Correct-Horse-12!")
    next(button for button in at.button if button.label == "Create account").click().run()

    at.text_input(key="auth_login_email").set_value("logout@example.com")
    at.text_input(key="auth_login_password").set_value("Correct-Horse-12!")
    next(button for button in at.button if button.label == "Sign in").click().run()
    assert at.session_state["authenticated_user_id"]

    at.session_state["active_resume_text"] = "PRIVATE RESUME CONTENT"
    next(button for button in at.button if button.label == "Sign out").click().run()
    assert not at.exception
    assert at.session_state["authenticated_user_id"] is None
    assert "active_resume_text" not in at.session_state



def test_public_guest_demo_uses_session_isolated_temporary_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "auth_ui.db"))
    monkeypatch.setenv("CAREERPILOT_STORAGE_DURABLE", "true")

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    demo_button = next(button for button in at.button if button.label == "Try public demo (no account)")
    demo_button.click().run()

    assert not at.exception
    assert at.session_state["guest_mode"] is True
    assert at.session_state["guest_visitor_id"] == at.session_state["visitor_id"]
    assert at.session_state["guest_db_path"].endswith("careerpilot_guest.db")
    assert "authenticated_user_id" not in at.session_state or at.session_state["authenticated_user_id"] is None
