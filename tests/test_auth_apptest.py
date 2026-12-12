"""Streamlit UI integration tests for authenticated mode."""
from pathlib import Path
import os
import time
import uuid

import pytest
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
    monkeypatch.setenv("TMPDIR", str(tmp_path / "temporary"))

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


def test_guest_session_storage_path_survives_refresh_and_isolates_visitors(tmp_path):
    from src.guest_session import guest_session_database_path

    token = str(uuid.uuid4())
    first_path = Path(guest_session_database_path(token, root=tmp_path))
    first_path.write_text("saved demo record", encoding="utf-8")

    refreshed_path = Path(guest_session_database_path(token, root=tmp_path))
    assert refreshed_path == first_path
    assert refreshed_path.read_text(encoding="utf-8") == "saved demo record"

    other_token = str(uuid.uuid4())
    other_path = Path(guest_session_database_path(other_token, root=tmp_path))
    assert other_path != first_path
    assert other_path.parent != first_path.parent

    with pytest.raises(ValueError):
        guest_session_database_path("../../not-a-session", root=tmp_path)


def test_guest_demo_restores_from_refresh_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "auth_ui.db"))
    monkeypatch.setenv("CAREERPILOT_STORAGE_DURABLE", "true")
    monkeypatch.setenv("TMPDIR", str(tmp_path / "temporary"))

    token = str(uuid.uuid4())
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.query_params["guest_session"] = token
    at.run()

    assert not at.exception
    assert at.session_state["guest_mode"] is True
    assert at.session_state["guest_visitor_id"] == token
    assert Path(at.session_state["guest_db_path"]).parts[-2:] == (
        token,
        "careerpilot_guest.db",
    )


def test_guest_session_directory_permissions_are_restricted_on_posix(tmp_path):
    from src.guest_session import guest_session_database_path

    path = Path(guest_session_database_path(str(uuid.uuid4()), root=tmp_path))
    if os.name != "nt":
        assert path.parent.stat().st_mode & 0o777 == 0o700
        assert (path.parent / ".last_accessed").stat().st_mode & 0o777 == 0o600


def test_expired_guest_sessions_are_cleaned_without_touching_active_sessions(tmp_path):
    from src.guest_session import cleanup_expired_guest_sessions, guest_session_database_path

    expired_token = str(uuid.uuid4())
    active_token = str(uuid.uuid4())
    expired_db = Path(guest_session_database_path(expired_token, root=tmp_path))
    active_db = Path(guest_session_database_path(active_token, root=tmp_path))
    expired_marker = expired_db.parent / ".last_accessed"
    old_time = time.time() - (8 * 24 * 60 * 60)
    os.utime(expired_marker, (old_time, old_time))
    os.utime(expired_db.parent, (old_time, old_time))

    removed = cleanup_expired_guest_sessions(tmp_path)
    assert removed == 1
    assert not expired_db.parent.exists()
    assert active_db.parent.exists()


def test_guest_session_storage_rejects_symlinked_root(tmp_path):
    from src.guest_session import guest_session_database_path

    real_root = tmp_path / "real_guest_storage"
    real_root.mkdir()
    linked_root = tmp_path / "linked_guest_storage"
    try:
        linked_root.symlink_to(real_root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are not available on this platform.")

    with pytest.raises(ValueError, match="must not be a symlink"):
        guest_session_database_path(str(uuid.uuid4()), root=linked_root)

    assert list(real_root.iterdir()) == []


def test_guest_session_storage_rejects_symlinked_session_directory(tmp_path):
    from src.guest_session import guest_session_database_path

    token = str(uuid.uuid4())
    real_session = tmp_path / "real_session"
    real_session.mkdir()
    linked_session = tmp_path / token
    try:
        linked_session.symlink_to(real_session, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are not available on this platform.")

    with pytest.raises(ValueError, match="Guest session directory must be a real directory"):
        guest_session_database_path(token, root=tmp_path)

    assert list(real_session.iterdir()) == []
