"""CareerPilot AI - Main Streamlit Application.
Your Career. Your Potential. Powered by AI.
"""
import html
import hashlib
import io
import json
import os
import uuid
from pathlib import Path
import pandas as pd
import streamlit as st

from src.database_factory import create_database
from src.postgres_storage import PostgresConfig, apply_postgres_migrations
from src.storage_config import authentication_storage_readiness
from src.auth import AuthService
from src.document_parser import DocumentParser, DocumentValidationError
from src.gemini_service import GeminiService, load_gemini_api_key_with_source
from src.resume_analyzer import ResumeAnalyzer
from src.job_matcher import JobMatcher
from src.interview_coach import InterviewCoach
from src.career_roadmap import CareerRoadmapGenerator

# Page Configuration
st.set_page_config(
    page_title="CareerPilot AI | Your Career Powered by AI",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STYLE_PATH = BASE_DIR / "assets" / "style.css"

# Load Custom CSS
if STYLE_PATH.exists():
    with open(STYLE_PATH, "r", encoding="utf-8") as f:
        st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


# Read backend settings from environment first, then Streamlit secrets.
def _config_value(env_name: str, secret_name: str, default: str = "") -> str:
    env_value = os.environ.get(env_name, "").strip()
    if env_value:
        return env_value
    try:
        return str(st.secrets.get(secret_name, default)).strip()
    except Exception:
        return default


_STORAGE_BACKEND = _config_value("CAREERPILOT_STORAGE_BACKEND", "CAREERPILOT_STORAGE_BACKEND", "sqlite").lower()
_DATABASE_URL = _config_value("CAREERPILOT_DATABASE_URL", "CAREERPILOT_DATABASE_URL", "")
_DB_PATH = os.environ.get("CAREERPILOT_DB_PATH", "").strip()

# Initialize shared services. Apply versioned PostgreSQL migrations before
# constructing the repository so account/data tables are ready on first boot.
@st.cache_resource
def get_database(storage_backend: str, db_path: str, database_url: str):
    sqlite_path = db_path or str(DATA_DIR / "careerpilot.db")
    if storage_backend == "postgresql":
        config = PostgresConfig.from_env({"CAREERPILOT_DATABASE_URL": database_url})
        apply_postgres_migrations(config)
    return create_database(storage_backend, sqlite_path, database_url)


try:
    db = get_database(_STORAGE_BACKEND, _DB_PATH, _DATABASE_URL)
except Exception:
    st.error("Database configuration is invalid or unavailable. Check the selected storage backend and connection settings.")
    st.stop()

# Authentication is opt-in and fails closed unless durable storage is explicitly configured.
_auth_requested = _config_value("CAREERPILOT_AUTH_ENABLED", "AUTH_ENABLED", "false")
_storage_acknowledged = _config_value(
    "CAREERPILOT_STORAGE_DURABLE", "CAREERPILOT_STORAGE_DURABLE", "false"
)
_storage_location = _DB_PATH if _STORAGE_BACKEND == "sqlite" else _DATABASE_URL
AUTH_ENABLED, _storage_readiness_message = authentication_storage_readiness(
    _auth_requested,
    _storage_location,
    _storage_acknowledged,
)
if str(_auth_requested).strip().lower() in {"1", "true", "yes", "on"} and not AUTH_ENABLED:
    st.warning(_storage_readiness_message)

auth_service = AuthService(db) if AUTH_ENABLED else None

if AUTH_ENABLED:
    if "authenticated_user_id" not in st.session_state:
        st.session_state.authenticated_user_id = None
        st.session_state.authenticated_email = None

    if not st.session_state.authenticated_user_id:
        st.title("🔐 Welcome to CareerPilot AI")
        st.caption("Sign in to access your private career workspace, or create an account.")
        login_tab, register_tab = st.tabs(["Sign in", "Create account"])
        with login_tab:
            with st.form("account_login_form"):
                login_email = st.text_input("Email address", key="auth_login_email")
                login_password = st.text_input("Password", type="password", key="auth_login_password")
                login_submit = st.form_submit_button("Sign in", type="primary", width="stretch")
            if login_submit:
                account, message = auth_service.authenticate(login_email, login_password)
                if account:
                    # Clear any prior account/guest context before binding this session to the account.
                    for state_key in list(st.session_state.keys()):
                        if state_key not in {"authenticated_user_id", "authenticated_email"}:
                            del st.session_state[state_key]
                    st.session_state.authenticated_user_id = account["id"]
                    st.session_state.authenticated_email = account["email"]
                    st.rerun()
                st.error(message)
        with register_tab:
            st.info("Your email is used as an account identifier; this version does not verify email ownership.")
            with st.form("account_register_form"):
                register_email = st.text_input("Email address", key="auth_register_email")
                register_password = st.text_input("Password (minimum 12 characters)", type="password", key="auth_register_password")
                register_confirm = st.text_input("Confirm password", type="password", key="auth_register_confirm")
                register_submit = st.form_submit_button("Create account", width="stretch")
            if register_submit:
                try:
                    created, message = auth_service.register(register_email, register_password, register_confirm)
                    (st.success if created else st.error)(message)
                except Exception:
                    st.error("Account creation is temporarily unavailable. Please try again.")
        st.caption("Passwords are stored as Argon2id hashes. Existing anonymous records are not automatically transferred.")
        st.stop()

    visitor_id = st.session_state.authenticated_user_id
    # Keep the authenticated owner ID explicit in session state for all scoped operations.
    st.session_state.visitor_id = visitor_id
else:
    # Backward-compatible guest mode: isolated to this Streamlit browser session.
    if "visitor_id" not in st.session_state:
        st.session_state.visitor_id = str(uuid.uuid4())
    visitor_id = st.session_state.visitor_id
