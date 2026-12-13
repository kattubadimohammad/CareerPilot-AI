"""CareerPilot AI - Main Streamlit Application.
Your Career. Your Potential. Powered by AI.
"""
import html
import hashlib
import io
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path
import pandas as pd
import streamlit as st

from src.database_factory import create_database
from src.postgres_storage import PostgresConfig, apply_postgres_migrations
from src.storage_config import authentication_storage_readiness
from src.auth import AuthService
from src.guest_session import guest_session_database_path
from src.resume_diagnostics import build_resume_consistency_report
from src.resume_loader import load_saved_resume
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
# constructing the repository so required tables are ready on first boot.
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
    if "guest_mode" not in st.session_state:
        st.session_state.guest_mode = False

    # Streamlit session state is reset by a full browser refresh. Restore the
    # anonymous demo identity from its opaque URL token so the same temporary
    # SQLite database is reused by that browser session.
    if not st.session_state.authenticated_user_id and not st.session_state.guest_mode:
        guest_token = st.query_params.get("guest_session", "")
        if guest_token:
            try:
                restored_db_path = guest_session_database_path(guest_token)
            except ValueError:
                st.query_params.pop("guest_session", None)
            else:
                st.session_state.guest_mode = True
                st.session_state.guest_visitor_id = str(uuid.UUID(guest_token))
                st.session_state.guest_db_path = restored_db_path

    if not st.session_state.authenticated_user_id and not st.session_state.guest_mode:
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
        st.divider()
        st.caption("Want to explore first? Public demo data is kept in temporary, session-isolated storage and is not saved to your account. Do not share your demo URL; it contains your temporary session access token.")
        if st.button("Try public demo (no account)", type="secondary", width="stretch"):
            guest_token = str(uuid.uuid4())
            st.query_params["guest_session"] = guest_token
            st.session_state.guest_mode = True
            st.session_state.guest_db_path = guest_session_database_path(guest_token)
            st.session_state.guest_visitor_id = guest_token
            st.rerun()
        st.stop()

    if st.session_state.guest_mode:
        # Keep anonymous demo activity out of the shared Neon account database.
        # Each browser session gets a separate temporary SQLite database.
        guest_token = st.session_state.get("guest_visitor_id") or st.query_params.get("guest_session", "")
        guest_db_path = st.session_state.get("guest_db_path")
        if not guest_db_path:
            guest_db_path = guest_session_database_path(guest_token)
            st.session_state.guest_db_path = guest_db_path
        db = get_database("sqlite", guest_db_path, "")
        visitor_id = st.session_state.get("guest_visitor_id") or str(uuid.uuid4())
        st.session_state.guest_visitor_id = visitor_id
        st.session_state.visitor_id = visitor_id
        auth_service = None
    else:
        visitor_id = st.session_state.authenticated_user_id
        # Keep the authenticated owner ID explicit in session state for all scoped operations.
        st.session_state.visitor_id = visitor_id
else:
    # Backward-compatible guest mode: isolated to this Streamlit browser session.
    if "visitor_id" not in st.session_state:
        st.session_state.visitor_id = str(uuid.uuid4())
    visitor_id = st.session_state.visitor_id


def get_gemini_api_key() -> tuple[str, str]:
    """Load the key and preserve the exact source reported by the service helper."""
    return load_gemini_api_key_with_source()

# Load key securely on every run/rerun to reflect secrets or env changes
current_api_key, current_key_source = get_gemini_api_key()
st.session_state.gemini_api_key = current_api_key
st.session_state.gemini_key_source = current_key_source

if "gemini_service" not in st.session_state:
    st.session_state.gemini_service = GeminiService(api_key=st.session_state.gemini_api_key)
elif st.session_state.gemini_service.api_key != st.session_state.gemini_api_key:
    st.session_state.gemini_service.set_api_key(st.session_state.gemini_api_key)

if "active_resume_data" not in st.session_state:
    st.session_state.active_resume_data = None

if "active_resume_text" not in st.session_state:
    st.session_state.active_resume_text = ""

if "active_resume_id" not in st.session_state:
    st.session_state.active_resume_id = None

if "active_resume_is_demo" not in st.session_state:
    st.session_state.active_resume_is_demo = False

if "last_analyzed_file_sig" not in st.session_state:
    st.session_state.last_analyzed_file_sig = None


def _persisted_resume_id(value: object) -> int | None:
    """Return a valid SQLite integer resume ID or None (never sentinel strings like 'demo_profile')."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# Built-in fallback demonstration assets so live cloud/ephemeral deployments work without local fixtures
_BUILTIN_SAMPLE_RESUME_TEXT = """ALEX MORGAN
alex.morgan@email.com | (555) 234-5678 | San Francisco, CA | linkedin.com/in/alexmorgan
EXECUTIVE SUMMARY
Results-driven Senior Backend Engineer with 6+ years of experience architecting distributed cloud systems, high-throughput microservices, and automated data pipelines.
CORE SKILLS
- Programming Languages: Python, Go, SQL, Bash
- Frameworks & Libraries: FastAPI, Flask, Django, Pandas, Pytest
- Cloud & DevOps: AWS (EC2, S3, RDS, Lambda), Docker, Kubernetes, Terraform, CI/CD, GitHub Actions
- Databases & Storage: PostgreSQL, Redis, MongoDB, Kafka, SQLite
- Practices & Architecture: System Design, Microservices, Agile, REST APIs, Unit Testing, Code Review
PROFESSIONAL EXPERIENCE
Senior Software Engineer | CloudScale Systems Inc. | San Francisco, CA
2021 - Present
- Architected and deployed microservices backend handling 15M daily requests with 99.99% uptime SLA.
- Reduced API p99 latency by 38% through Redis caching layers and PostgreSQL query index optimization.
- Spearheaded company-wide migration to automated CI/CD pipelines via GitHub Actions, reducing deployment cycle from 45 minutes to 7 minutes.
- Optimized AWS cloud resource provisioning using Terraform, cutting monthly infrastructure expenditures by $120,000.
- Mentored 4 junior engineers and led bi-weekly technical architecture design reviews.
Software Engineer | Apex Data Labs | Austin, TX
2018 - 2021
- Developed scalable REST APIs using Python and FastAPI serving over 800,000 active web users.
- Automated data extraction pipelines with Pandas and Celery, accelerating analytics reporting by 45%.
- Implemented comprehensive test suites achieving 92% code coverage using Pytest.
- Collaborated with frontend engineers to build seamless state-synchronized interfaces.
EDUCATION
Bachelor of Science in Computer Science
University of California, Berkeley | 2018"""

_BUILTIN_SAMPLE_JOB_TEXT = """Title: Senior Backend Cloud Engineer
Company: Horizon Cloud Innovations
Location: Remote (US)

About Horizon:
Horizon Cloud Innovations powers enterprise infrastructure for modern fintech platforms. We are seeking a Senior Backend Cloud Engineer to drive the evolution of our high-volume financial transaction platform.

What You Will Do:
- Architect, build, and maintain resilient backend microservices in Python (FastAPI/Django).
- Design and manage scalable PostgreSQL databases, Redis caching layers, and Kafka streaming pipelines.
- Deploy and orchestrate services in Kubernetes on AWS infrastructure managed via Terraform.
- Champion engineering excellence, automated testing (Pytest), CI/CD automation, and rigorous code reviews.
- Troubleshoot production issues and collaborate with product teams on high-impact technical roadmaps.

Requirements & Qualifications:
- 5+ years of software engineering experience in backend or cloud systems.
- Deep expertise with Python, REST APIs, and asynchronous programming.
- Hands-on experience with AWS, Docker, Kubernetes, and Terraform.
- Strong database knowledge including PostgreSQL query tuning and Redis cache management.
- Experience with message queues or event streaming (Kafka, RabbitMQ, or Celery).
- Proven ability to write clean, maintainable code with comprehensive unit testing.
- Strong communication skills and cross-functional leadership ability."""


def _build_builtin_sample_pdf() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 50), _BUILTIN_SAMPLE_RESUME_TEXT, fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _build_builtin_sample_docx() -> bytes:
    from docx import Document

    document = Document()
    for line in _BUILTIN_SAMPLE_RESUME_TEXT.splitlines():
        if line.strip():
            document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# Helper to load sample files with in-memory fallback when local sample fixtures are absent
def load_sample_file(filename: str) -> bytes:
    filepath = DATA_DIR / filename
    if filepath.exists():
        return filepath.read_bytes()
    if filename == "sample_resume.pdf":
        return _build_builtin_sample_pdf()
    if filename == "sample_resume.docx":
        return _build_builtin_sample_docx()
    return b""


def load_sample_text(filename: str) -> str:
    filepath = DATA_DIR / filename
    if filepath.exists():
        return filepath.read_text(encoding="utf-8")
    if filename == "sample_job.txt":
        return _BUILTIN_SAMPLE_JOB_TEXT
    return ""


# Sidebar Configuration & Navigation
with st.sidebar:
    st.markdown("## 🚀 **CareerPilot AI**")
    st.caption("Your Career. Your Potential. Powered by AI.")
    st.divider()

    # Navigation Menu
    nav_selection = st.radio(
        "Navigation",
        [
            "📊 Executive Dashboard",
            "📄 Resume Intelligence",
            "🎯 Job Matcher & ATS",
            "🎤 Interview Coach",
            "🗺️ Career Roadmap",
        ],
        index=0,
    )

    st.divider()

    # Gemini AI Service Settings & Diagnostics (Key loaded securely via Secrets/Env)
    st.markdown("### 🔑 AI Service Settings")

    is_configured = st.session_state.gemini_service.is_configured()
    key_source = st.session_state.get("gemini_key_source", "none")

    # Safe diagnostics explain why Gemini is inactive without exposing credentials.
    with st.expander("Gemini configuration diagnostics"):
        diagnostics = st.session_state.gemini_service.get_diagnostic_info()
        st.write(f"**Secret detected:** {'Yes' if diagnostics['key_detected'] else 'No'}")
        st.write(f"**Detected source:** {diagnostics['source_detected']}")
        st.write(f"**Key length:** {diagnostics['key_length']} characters")
        st.write(f"**Recognized key prefix:** {diagnostics['key_prefix']}")
        st.write(f"**Format check:** {diagnostics['format_status']}")
        st.write(f"**Streamlit Secrets available:** {'Yes' if diagnostics['st_secrets_available'] else 'No'}")
        st.write(f"**Secret names visible to app:** {', '.join(diagnostics['st_secrets_keys']) or 'None'}")
        st.write(f"**Primary model:** {diagnostics.get('primary_model', 'gemini-3.5-flash')}")
        st.write(f"**Fallback model:** {diagnostics.get('fallback_model', 'gemini-3.5-flash-lite')}")
        if diagnostics.get("last_used_model"):
            st.write(f"**Active model in session:** `{diagnostics['last_used_model']}`")
        if diagnostics.get("last_failover_diagnostics"):
            st.markdown("**Recent Attempt / Failover Log:**")
            for item in diagnostics["last_failover_diagnostics"]:
                err_detail = f" — {item.get('error', '')}" if item.get('error') else ""
                st.write(f"- `{item['model']}`: {item['status']}{err_detail}")
        if diagnostics.get("last_error_safe"):
            st.caption(f"ℹ️ {diagnostics['last_error_safe']}")
        st.caption("For security, the API key value is never displayed.")

    # Model Selection: Primary gemini-3.5-flash, Fallback gemini-3.5-flash-lite
    selected_model = st.selectbox(
        "Gemini Model",
        ["gemini-3.5-flash", "gemini-3.5-flash-lite"],
        index=0,
        key="gemini_model_select",
        help="Primary model is gemini-3.5-flash with automatic failover to gemini-3.5-flash-lite.",
    )
    st.session_state.gemini_service.model_name = selected_model

    # A connection result is session-scoped and tied to the model that was tested.
    if st.session_state.get("gemini_connection_tested_model") != selected_model:
        st.session_state.gemini_connection_status = None
        st.session_state.gemini_connection_message = None

    if st.button("Test API Connection", width="stretch"):
        with st.spinner("Testing connection..."):
            ok, msg = st.session_state.gemini_service.test_connection()
        st.session_state.gemini_connection_status = ok
        st.session_state.gemini_connection_tested_model = selected_model
        st.session_state.gemini_connection_message = msg

    if is_configured:
        source_label = "Streamlit Secrets" if key_source.startswith("st.secrets[") else "Environment"
        connection_ok = st.session_state.get("gemini_connection_status") is True
        connection_failed = st.session_state.get("gemini_connection_status") is False
        if connection_ok:
            status_text = f"Connected: {st.session_state.gemini_connection_message}"
            status_color, border_color = "#065F46", "#A7F3D0"
            background = "#ECFDF5"
        elif connection_failed:
            status_text = f"Connection failed: {st.session_state.gemini_connection_message}"
            status_color, border_color = "#991B1B", "#FECACA"
            background = "#FEF2F2"
        else:
            status_text = "Connection not verified — use Test API Connection."
            status_color, border_color = "#475569", "#CBD5E1"
            background = "#F8FAFC"
        st.markdown(
            f"<div style='background: {background}; border: 1px solid {border_color}; border-radius: 6px; padding: 6px 10px; margin-bottom: 8px;'>"
            f"<span style='color: #065F46; font-weight: 600; font-size: 0.85rem;'>● Key format accepted ({source_label})</span>"
            f"<div style='color: {status_color}; font-size: 0.75rem;'>{html.escape(status_text)}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        if connection_ok:
            st.success(st.session_state.gemini_connection_message)
        elif connection_failed:
            st.error(st.session_state.gemini_connection_message)
    else:
        st.session_state.gemini_connection_status = None
        st.session_state.gemini_connection_message = None
        st.markdown(
            "<div style='background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 6px 10px; margin-bottom: 8px;'>"
            "<span style='color: #475569; font-weight: 600; font-size: 0.85rem;'>○ Fallback Mode (Deterministic)</span>"
            "</div>",
            unsafe_allow_html=True,
        )

    st.divider()

    if AUTH_ENABLED and st.session_state.get("guest_mode"):
        st.caption("Public demo · temporary session storage")
        if st.button("Exit demo", width="stretch"):
            guest_token = st.session_state.get("guest_visitor_id")
            guest_db_path = st.session_state.get("guest_db_path")
            if guest_db_path:
                shutil.rmtree(Path(guest_db_path).parent, ignore_errors=True)
            st.query_params.pop("guest_session", None)
            for state_key in list(st.session_state.keys()):
                del st.session_state[state_key]
            st.rerun()
    elif AUTH_ENABLED:
        st.caption(f"Signed in as {st.session_state.authenticated_email}")
        if st.button("Sign out", width="stretch"):
            # Remove resume text, evaluations, and widget state before ending the account session.
            for state_key in list(st.session_state.keys()):
                del st.session_state[state_key]
            st.rerun()

    # Database Quick Stats (live placeholder refreshed after page actions)
    sidebar_stats_placeholder = st.empty()

    def render_sidebar_stats(placeholder) -> None:
        current_stats = db.get_dashboard_stats(visitor_id)
        with placeholder.container():
            st.markdown("### 📈 Stored Records")
            st.write(f"- **Resumes Saved:** {current_stats['resumes_count']}")
            st.write(f"- **Job Matches:** {current_stats['matches_count']}")
            st.write(f"- **Interview Runs:** {current_stats['interviews_count']}")
            st.write(f"- **Roadmaps:** {current_stats['roadmaps_count']}")

    render_sidebar_stats(sidebar_stats_placeholder)

    if st.button("🗑️ Clear Active Session", width="stretch"):
        st.session_state.active_resume_data = None
        st.session_state.active_resume_text = ""
        st.session_state.active_resume_id = None
        st.session_state.active_resume_is_demo = False
        st.session_state.last_analyzed_file_sig = None
        st.rerun()


# ==============================================================================
# 1. EXECUTIVE DASHBOARD
# ==============================================================================
if nav_selection == "📊 Executive Dashboard":
    st.markdown(
        """
        <div class="hero-container">
            <h1 class="hero-title">Welcome to CareerPilot AI</h1>
            <p class="hero-tagline">Comprehensive, explainable AI intelligence for your resume, job fit, interview prep, and career velocity.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    stats = db.get_dashboard_stats(visitor_id)

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Parsed Resumes</div>
                <div class="metric-value">{stats['resumes_count']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Avg Job Match</div>
                <div class="metric-value">{stats['avg_match_score']}%</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col3:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Interview Score</div>
                <div class="metric-value">{stats['avg_interview_score']}%</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col4:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Roadmaps Built</div>
                <div class="metric-value">{stats['roadmaps_count']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<br>", unsafe_allow_html=True)

    # Quick Start Guide & Active Context
    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.subheader("🎯 Quick Start Workflow")
        st.markdown(
            """
            1. **Resume Intelligence**: Upload your resume in PDF or DOCX format (or load our demonstration profile). Get instant skill categorization, strengths, weaknesses, and score.
            2. **Job Matcher & ATS**: Compare your resume against any job description. Uncover matched vs missing skills, keyword frequencies, and ethical ATS optimization advice.
            3. **Interview Coach**: Generate role-specific behavioral (STAR) and technical questions. Receive instant scoring on relevance, clarity, and completeness.
            4. **Career Roadmap**: Map your skill gaps against target roles and receive prioritized P0/P1/P2 milestones with capstone projects.
            """
        )

        st.info("💡 **Tip**: CareerPilot AI operates fully standalone with a deterministic engine and upgrades dynamically to Google Gemini when an API key is provided.")

    with col_right:
        st.subheader("📄 Active Candidate Profile")
        if st.session_state.active_resume_data:
            res_data = st.session_state.active_resume_data
            st.success(f"**Loaded:** {res_data.get('candidate_name', 'Candidate')}")
            st.write(f"- **Email:** {res_data.get('email', 'N/A')}")
            st.write(f"- **Verified Skills:** {len(res_data.get('skills', []))} skills")
            st.write(f"- **Resume Score:** {res_data.get('score', 0)} / 100")
            st.write(f"- **Engine:** {'Gemini AI' if res_data.get('is_ai_generated') else 'Deterministic'}")
            if st.session_state.get("active_resume_is_demo"):
                st.warning("Synthetic demonstration data — Alex Morgan is fictional. Do not treat this profile or its achievements as real candidate evidence.")
        else:
            st.warning("No active resume loaded in this session.")
            if st.button("🚀 Load Sample Resume Now", type="primary", width="stretch"):
                sample_pdf = load_sample_file("sample_resume.pdf")
                if sample_pdf:
                    text, ftype = DocumentParser.extract_text(sample_pdf, "sample_resume.pdf")
                    analyzer = ResumeAnalyzer(st.session_state.gemini_service)
                    parsed = analyzer.analyze_resume(text, "sample_resume.pdf")
                    res_id = db.save_resume(
                        user_id=visitor_id,
                        filename="sample_resume.pdf",
                        file_type="pdf",
                        raw_text=text,
                        candidate_name=parsed.get("candidate_name", "Alex Morgan"),
                        parsed_data=parsed,
                    )
                    st.session_state.active_resume_data = parsed
                    st.session_state.active_resume_text = text
                    st.session_state.active_resume_id = res_id
                    st.session_state.active_resume_is_demo = True
                    st.session_state.last_analyzed_file_sig = "sample_resume.pdf"
                    st.success("Loaded demonstration resume into active session!")
                    st.rerun()

    # Recent Records History: show every owned record type, not only resumes.
    st.subheader("🕒 Recent Analysis History")
    recent_resumes = db.list_resumes(visitor_id)
    recent_matches = db.list_job_matches(visitor_id, limit=10)
    recent_interviews = db.list_interview_sessions(visitor_id, limit=10)
    recent_roadmaps = db.list_career_roadmaps(visitor_id, limit=10)

    # Read-only diagnostic: compare the aggregate count and history rows from
    # this same render without changing or deleting any stored records.
    with st.expander("🔎 Resume Count Diagnostic (read-only)"):
        report = build_resume_consistency_report(stats, recent_resumes, visitor_id, db)
        st.write(f"**Dashboard count:** {report['dashboard_count']}")
        st.write(f"**History rows:** {report['history_count']}")
        st.write(f"**Counts match:** {'Yes' if report['counts_match'] else 'No — investigate storage/session state'}")
        st.write(f"**Storage backend:** {report['storage_backend']}")
        st.write(f"**Storage file:** {report['storage_location']}")
        st.write(f"**Visitor ID (masked):** {report['visitor_id_masked']}")
        if report["resume_rows"]:
            st.dataframe(pd.DataFrame(report["resume_rows"]), width="stretch", hide_index=True)
        else:
            st.caption("No resume rows were returned for this visitor in this render.")

    history_tabs = st.tabs(["Resumes", "Job Matches", "Interview Sessions", "Career Roadmaps"])
    history_sets = [
        (history_tabs[0], recent_resumes, "No resume records in this browser session."),
        (history_tabs[1], recent_matches, "No job-match records in this browser session."),
        (history_tabs[2], recent_interviews, "No interview records in this browser session."),
        (history_tabs[3], recent_roadmaps, "No roadmap records in this browser session."),
    ]
    for tab, records, empty_message in history_sets:
        with tab:
            if records:
                st.dataframe(pd.DataFrame(records), width="stretch", hide_index=True)
            else:
                st.caption(empty_message)

    if recent_resumes:
        with st.expander("🛡️ Privacy & Data Management (Delete Resume & Associated Records)"):
            st.caption("Permanently delete a resume and its associated job matches, interviews, and roadmaps.")
            del_options = {r["id"]: f"#{r['id']} - {r['candidate_name']} ({r['filename']}) - {r['created_at']}" for r in recent_resumes}
            selected_del_id = st.selectbox("Select Resume to Permanently Delete", options=list(del_options.keys()), format_func=lambda x: del_options[x], key="del_resume_select")

            confirm_del = st.checkbox("I confirm I want to permanently delete this resume and all associated evaluations.", key="confirm_del_check")
            if st.button("🗑️ Permanently Delete Resume & Associated Records", type="secondary", disabled=not confirm_del):
                deleted_counts = db.delete_resume_and_associated(visitor_id, selected_del_id)
                if st.session_state.active_resume_id == selected_del_id:
                    st.session_state.active_resume_data = None
                    st.session_state.active_resume_text = ""
                    st.session_state.active_resume_id = None
                    st.session_state.active_resume_is_demo = False
                    st.session_state.last_analyzed_file_sig = None
                st.success(f"Permanently purged Resume #{selected_del_id} and all associated records: {deleted_counts['matches_deleted']} job matches, {deleted_counts['interviews_deleted']} interviews, {deleted_counts['roadmaps_deleted']} roadmaps.")
                st.rerun()

    st.info(
        "Privacy note: records are scoped to this anonymous browser session. "
        "A new session may not see records saved in an earlier session; "
        "cross-session account access requires authentication."
    )


# ==============================================================================
# 2. RESUME INTELLIGENCE
# ==============================================================================
elif nav_selection == "📄 Resume Intelligence":
    st.header("📄 Resume Intelligence")
    st.caption("Upload a resume in PDF or DOCX format for deep skill extraction, impact scoring, and actionable feedback.")

    col_upload, col_demo = st.columns([3, 1])

    with col_upload:
        uploaded_file = st.file_uploader(
            "Upload Resume (PDF or DOCX)",
            type=["pdf", "docx"],
            help="Supported formats: .pdf, .docx. Maximum file size: 10MB.",
            key="resume_file_uploader",
        )

    with col_demo:
        st.write("Or test instantly:")
        load_demo_pdf = st.button("📋 Load Sample PDF", width="stretch")
        load_demo_docx = st.button("📋 Load Sample DOCX", width="stretch")

    # Restore an existing resume from this visitor's own saved records.
    saved_resumes = db.list_resumes(visitor_id)
    if saved_resumes:
        st.divider()
        with st.expander("📂 Saved Resumes", expanded=True):
            saved_options = {
                row["id"]: f"#{row['id']} — {row.get('candidate_name') or 'Candidate'} ({row['filename']})"
                for row in saved_resumes
            }
            preferred_id = st.session_state.get("active_resume_id")
            saved_ids = list(saved_options)
            selected_saved_id = st.selectbox(
                "Choose a saved resume",
                options=saved_ids,
                format_func=lambda resume_id: saved_options[resume_id],
                index=saved_ids.index(preferred_id) if preferred_id in saved_options else 0,
                key="saved_resume_to_load",
            )
            if st.button("↩️ Load Selected Resume", type="primary", key="load_saved_resume_btn"):
                try:
                    loaded = load_saved_resume(db, visitor_id, selected_saved_id, st.session_state)
                    if loaded:
                        st.success(f"Loaded saved resume: {loaded.get('filename', 'Resume')}")
                        st.rerun()
                    st.error("That saved resume could not be found for this session.")
                except (KeyError, TypeError, ValueError):
                    st.error("The saved resume could not be loaded. Its stored analysis data may be incomplete.")

    file_bytes = None
    filename = ""

    is_demo_input = False
    if uploaded_file is not None:
        filename = uploaded_file.name
        file_bytes = uploaded_file.getvalue()
    elif load_demo_pdf:
        file_bytes = load_sample_file("sample_resume.pdf")
        filename = "sample_resume.pdf"
        is_demo_input = True
    elif load_demo_docx:
        file_bytes = load_sample_file("sample_resume.docx")
        filename = "sample_resume.docx"
        is_demo_input = True

    # Handle Upload & Analysis Workflow
    if uploaded_file is not None and len(file_bytes) == 0:
        st.error("⚠️ The uploaded file is empty (0 bytes). Please select a valid PDF or DOCX resume.")
    elif file_bytes and filename:
        import hashlib
        file_sig = hashlib.sha256(file_bytes).hexdigest()[:16]
        is_new_file = st.session_state.get("last_analyzed_file_sig") != file_sig

        # File status bar and manual Re-analyze trigger
        col_status, col_action = st.columns([3, 1])
        with col_status:
            file_kb = len(file_bytes) / 1024
            st.caption(f"📁 Document: **{html.escape(filename)}** ({file_kb:.1f} KB)")
        with col_action:
            if not is_new_file and st.session_state.active_resume_data:
                if st.button("🔄 Re-analyze Resume", width="stretch"):
                    is_new_file = True

        if is_new_file:
            try:
                with st.status(f"Processing {filename}...", expanded=True) as status_box:
                    status_box.write("📄 Step 1/4: Validating file integrity and magic bytes...")
                    raw_text, file_type = DocumentParser.extract_text(file_bytes, filename)

                    status_box.write("🔍 Step 2/4: Extracting structured skills, education, and career experience...")
                    analyzer = ResumeAnalyzer(st.session_state.gemini_service)
                    analysis_result = analyzer.analyze_resume(raw_text, filename)

                    status_box.write("💾 Step 3/4: Storing candidate record in database...")
                    res_id = db.save_resume(
                        user_id=visitor_id,
                        filename=filename,
                        file_type=file_type,
                        raw_text=raw_text,
                        candidate_name=analysis_result.get("candidate_name", "Candidate"),
                        parsed_data=analysis_result,
                    )

                    st.session_state.active_resume_data = analysis_result
                    st.session_state.active_resume_text = raw_text
                    st.session_state.active_resume_id = res_id
                    st.session_state.active_resume_is_demo = is_demo_input
                    st.session_state.last_analyzed_file_sig = file_sig

                    status_box.write("✨ Step 4/4: Finalizing resume score and intelligence...")
                    status_box.update(label=f"✅ Analysis Complete: {filename} (ID #{res_id})", state="complete", expanded=False)

                st.success(f"Successfully parsed and analyzed: **{filename}** (ID #{res_id})")
                st.rerun()

            except DocumentValidationError as dve:
                st.error(f"❌ Document Validation Error: {str(dve)}")
            except Exception as e:
                st.error(f"❌ Unexpected Error During Analysis: {str(e)}")

    # Display Active Resume Analysis
    if st.session_state.active_resume_data:
        data = st.session_state.active_resume_data
        st.divider()

        if st.session_state.get("active_resume_is_demo"):
            st.warning("Synthetic demonstration data — Alex Morgan is fictional. This sample is for testing only; its contact details, employers and achievements are not real candidate evidence.")

        # Engine Badge
        if data.get("is_ai_generated"):
            st.markdown(
                f"<div class='provider-badge-ai'>✨ {html.escape(str(data.get('provider_note', 'Generated with Gemini')))}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"<div class='provider-badge-fallback'>⚙️ {html.escape(str(data.get('provider_note', 'Deterministic Fallback')))}</div>",
                unsafe_allow_html=True,
            )

        # Candidate Header & Score
        col_cand, col_score = st.columns([3, 1])
        with col_cand:
            st.subheader(f"👤 {data.get('candidate_name', 'Candidate')}")
            contact_line = []
            if data.get("email"):
                contact_line.append(f"📧 {data['email']}")
            if data.get("phone"):
                contact_line.append(f"📞 {data['phone']}")
            if contact_line:
                st.markdown(" • ".join(contact_line))
            if data.get("summary"):
                st.markdown(f"*{data['summary']}*")

        with col_score:
            score = data.get("score", 75)
            st.metric("Resume Score", f"{score}/100")
            st.progress(score / 100)

        # Tabbed Details
        tab_skills, tab_exp_edu, tab_critique, tab_raw = st.tabs(
            ["🛠️ Verified Skills", "💼 Experience & Education", "💡 Strengths & Feedback", "📝 Raw Extracted Text"]
        )

        with tab_skills:
            st.write(f"**Identified Skills ({len(data.get('skills', []))}):**")
            pills_html = " ".join(
                [f"<span class='skill-pill pill-neutral'>{html.escape(str(s))}</span>" for s in data.get("skills", [])]
            )
            st.markdown(pills_html if pills_html else "*No explicit skills detected.*", unsafe_allow_html=True)

        with tab_exp_edu:
            col_exp, col_edu = st.columns(2)
            with col_exp:
                st.markdown("#### 💼 Experience Entries")
                exp_list = data.get("experience", [])
                if exp_list:
                    for exp in exp_list:
                        with st.expander(f"{exp.get('role', 'Role')} - {exp.get('company', 'Company')}", expanded=True):
                            st.write(exp.get("highlights", ""))
                else:
                    st.caption("No structured experience entries identified.")

            with col_edu:
                st.markdown("#### 🎓 Education Entries")
                edu_list = data.get("education", [])
                if edu_list:
                    for edu in edu_list:
                        st.markdown(f"- **{edu.get('degree', 'Degree')}**")
                        st.caption(f"{edu.get('institution', 'Institution')} • {edu.get('year', 'Year')}")
                else:
                    st.caption("No structured education entries identified.")

        with tab_critique:
            col_str, col_weak = st.columns(2)
            with col_str:
                st.markdown("#### ✅ Strengths")
                for s in data.get("strengths", []):
                    st.markdown(f"- {s}")

            with col_weak:
                st.markdown("#### ⚠️ Areas for Improvement")
                for w in data.get("weaknesses", []):
                    st.markdown(f"- {w}")

            st.markdown("#### 🎯 Actionable Recommendations")
            for f in data.get("feedback", []):
                st.info(f)

        with tab_raw:
            st.text_area("Full Document Text", st.session_state.active_resume_text, height=300)
    else:
        st.divider()
        st.info("💡 **Ready to analyze**: Upload your resume in PDF or DOCX format above (or load a sample profile) to view instant AI & deterministic skill extraction, scoring, and actionable feedback.")


# ==============================================================================
# 3. JOB MATCHER & ATS OPTIMIZER
# ==============================================================================
elif nav_selection == "🎯 Job Matcher & ATS":
    st.header("🎯 Job Matcher & ATS Optimizer")
    st.caption("Compare your resume against any target job description. Identify keyword gaps and receive honest ATS optimization advice.")

    # Guardrail Callout
    st.markdown(
        """
        <div class="guardrail-box">
            <strong>🛡️ Ethical ATS Optimization Guardrail:</strong>
            CareerPilot AI strictly advises against fabricating or exaggerating qualifications.
            Only incorporate keywords and competencies that truthfully represent your experience.
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Candidate Resume Selection
    resumes_list = db.list_resumes(visitor_id)
    selected_resume_id = None

    if resumes_list:
        options = {r["id"]: f"#{r['id']} - {r['candidate_name']} ({r['filename']})" for r in resumes_list}
        default_index = 0
        if st.session_state.active_resume_id in options:
            default_index = list(options.keys()).index(st.session_state.active_resume_id)

        selected_resume_id = st.selectbox(
            "Select Resume for Job Comparison",
            options=list(options.keys()),
            format_func=lambda x: options[x],
            index=default_index,
        )
        selected_resume_option = next((r for r in resumes_list if r["id"] == selected_resume_id), None)
        if selected_resume_option and str(selected_resume_option.get("filename", "")).startswith("sample_resume."):
            st.warning("Synthetic demonstration data — this sample candidate and all associated achievements are fictional.")
    else:
        st.warning("No saved resume found yet. Upload yours in Resume Intelligence or start instantly below:")
        if st.button("🚀 Load Demo Profile & Sample JD", type="secondary", width="stretch", key="job_matcher_instant_demo_btn"):
            sample_pdf = load_sample_file("sample_resume.pdf")
            if sample_pdf:
                text, ftype = DocumentParser.extract_text(sample_pdf, "sample_resume.pdf")
                analyzer = ResumeAnalyzer(st.session_state.gemini_service)
                parsed = analyzer.analyze_resume(text, "sample_resume.pdf")
                res_id = db.save_resume(
                        user_id=visitor_id,
                        filename="sample_resume.pdf",
                    file_type=ftype,
                    raw_text=text,
                    candidate_name=parsed.get("candidate_name", "Alex Morgan"),
                    parsed_data=parsed,
                )
                st.session_state.active_resume_data = parsed
                st.session_state.active_resume_text = text
                st.session_state.active_resume_id = res_id
                st.session_state.active_resume_is_demo = True
                st.session_state.last_analyzed_file_sig = "sample_resume.pdf"
                sample_jd = load_sample_text("sample_job.txt")
                st.session_state.cached_jd_text = sample_jd
                st.session_state.job_description_input = sample_jd
                st.session_state.target_job_title_input = ""
                st.rerun()

    col_jd_head, col_demo_job, col_clear_job = st.columns([3, 1, 1])
    with col_jd_head:
        target_title = st.text_input(
            "Target Job Title (Optional)",
            value="",
            placeholder="Leave blank to infer from job description (e.g., Supply Chain Analyst)",
            key="target_job_title_input",
        )
    with col_demo_job:
        st.write(" ")
        load_demo_jd = st.button("📋 Load Sample JD", width="stretch", key="load_sample_jd_btn")
    with col_clear_job:
        st.write(" ")
        clear_jd = st.button("🧹 Clear JD", width="stretch", key="clear_jd_btn")

    if "cached_jd_text" not in st.session_state:
        st.session_state.cached_jd_text = ""

    if load_demo_jd:
        sample_jd = load_sample_text("sample_job.txt")
        st.session_state.cached_jd_text = sample_jd
        st.session_state.job_description_input = sample_jd
        st.rerun()

    if clear_jd:
        st.session_state.cached_jd_text = ""
        st.session_state.job_description_input = ""
        st.rerun()

    if "job_description_input" not in st.session_state:
        st.session_state.job_description_input = st.session_state.cached_jd_text

    job_description_text = st.text_area(
        "Paste Job Description",
        height=220,
        placeholder="Paste full job description including requirements and responsibilities here...",
        key="job_description_input",
    )
    st.session_state.cached_jd_text = job_description_text

    if st.button("⚡ Run Job & ATS Match", type="primary", width="stretch"):
        if not selected_resume_id:
            st.error("Please select a resume before matching.")
        elif not job_description_text.strip():
            st.error("Please paste or load a job description.")
        else:
            resume_record = db.get_resume(visitor_id, selected_resume_id)
            if not resume_record:
                st.error("Could not fetch selected resume.")
            else:
                with st.spinner("Analyzing skill compatibility and ATS keyword alignment..."):
                    resume_skills = resume_record["parsed_data"].get("skills", [])
                    raw_resume_text = resume_record["raw_text"]

                    matcher = JobMatcher(st.session_state.gemini_service)
                    explicit_title = target_title.strip()
                    match_result = matcher.match_resume_to_job(
                        resume_text=raw_resume_text,
                        resume_skills=resume_skills,
                        job_text=job_description_text,
                        job_title=explicit_title if explicit_title else "Target Position",
                    )

                    resolved_title = match_result.get("job_title") or explicit_title or "Target Position"

                    # Persist to database
                    match_id = db.save_job_match(
                        user_id=visitor_id,
                        resume_id=selected_resume_id,
                        job_title=resolved_title,
                        job_description=job_description_text,
                        match_score=match_result["overall_score"],
                        match_data=match_result,
                    )

                    st.session_state.latest_match_result = match_result
                    st.success(f"Match analysis completed and saved (Record #{match_id})!")

    # Display Results
    if "latest_match_result" in st.session_state:
        m = st.session_state.latest_match_result
        st.divider()

        # Engine note
        if m.get("is_ai_generated"):
            st.markdown(f"<div class='provider-badge-ai'>✨ {html.escape(str(m.get('provider_note', '')))}</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='provider-badge-fallback'>⚙️ {html.escape(str(m.get('provider_note', '')))}</div>", unsafe_allow_html=True)

        # Score and Breakdown Cards
        col_main_score, col_sub1, col_sub2, col_sub3 = st.columns(4)
        with col_main_score:
            st.metric("Compatibility Score", f"{m['overall_score']}%")
            st.progress(m["overall_score"] / 100)

        subs = m.get("sub_scores", {})
        with col_sub1:
            st.metric("Skills Alignment (55%)", f"{subs.get('skills_alignment', 0)}%")
        with col_sub2:
            st.metric("ATS Keyword Overlap (25%)", f"{subs.get('ats_keyword_density', 0)}%")
        with col_sub3:
            st.metric("Seniority Alignment (20%)", f"{subs.get('seniority_experience_alignment', 0)}%")

        st.markdown("<br>", unsafe_allow_html=True)

        # Matched vs Missing Skills
        col_matched, col_missing = st.columns(2)
        with col_matched:
            st.markdown(f"#### ✅ Matched Requirements ({len(m.get('matched_skills', []))})")
            if m.get("matched_skills"):
                pills = " ".join([f"<span class='skill-pill pill-matched'>✓ {html.escape(str(s))}</span>" for s in m["matched_skills"]])
                st.markdown(pills, unsafe_allow_html=True)
            else:
                st.caption("No direct skill matches detected.")

        with col_missing:
            st.markdown(f"#### ⚠️ Missing Requirements ({len(m.get('missing_skills', []))})")
            if m.get("missing_skills"):
                pills = " ".join([f"<span class='skill-pill pill-missing'>✗ {html.escape(str(s))}</span>" for s in m["missing_skills"]])
                st.markdown(pills, unsafe_allow_html=True)
            else:
                st.success("All target technical skills matched!")

        partial_skills = m.get("partially_matched_skills", [])
        if partial_skills:
            st.markdown(f"#### ◐ Related Evidence — Review ({len(partial_skills)})")
            st.caption("Related wording was found, but it is not treated as a confirmed skill match.")
            partial_pills = " ".join(
                [f"<span class='skill-pill pill-neutral'>◐ {html.escape(str(skill))}</span>" for skill in partial_skills]
            )
            st.markdown(partial_pills, unsafe_allow_html=True)
            with st.expander("Why these requirements were partially matched"):
                for skill in partial_skills:
                    reason = m.get("skill_evidence", {}).get(skill, {}).get("reason", "Related evidence found")
                    st.write(f"- **{skill}:** {reason}")

        with st.expander("How the compatibility score is calculated"):
            st.write("Skills alignment: 55% · ATS keyword overlap: 25% · Seniority/experience alignment: 20%.")
            st.write(f"Direct skill matches: {m.get('matched_skills_count', 0)} / {m.get('required_skills_count', 0)}")
            st.write(f"Partial evidence: {m.get('partial_skills_count', 0)}")
            seniority_title = m.get("job_title_used_for_seniority") or "Not specified (evaluated as non-senior)"
            st.write(f"Seniority evaluated against job title: {seniority_title}")
            if m.get("required_years_experience") is not None:
                st.write(f"Experience requirement: {m.get('required_years_experience')} years")
            if m.get("candidate_years_experience") is not None:
                st.write(f"Resume-stated experience: {m.get('candidate_years_experience')} years")

        # High-Frequency ATS Keywords
        st.markdown("#### 🔍 High-Frequency Job Posting Keywords")
        st.caption("Company names and location labels are excluded where identifiable. Frequency-ranked terms are prompts for review, not a substitute for reading the full job description.")
        kw_pills = " ".join([f"<span class='skill-pill pill-neutral'>{html.escape(str(kw))}</span>" for kw in m.get("top_keywords", [])])
        st.markdown(kw_pills, unsafe_allow_html=True)

        # Truth-Shield Verification Summary & Evidence-Grounded Bullet Suggestions
        audit = m.get("rewrite_audit", {})
        placeholder_count = int(audit.get("placeholder_fallback_count", 0))
        if audit.get("mode") == "ai_verified":
            blocked = int(audit.get("blocked", 0))
            approved = int(audit.get("approved", 0))
            reasons = ", ".join(audit.get("blocked_reasons", []))
            if blocked > 0:
                msg = (
                    f"🛡️ **Truth-Shield Verification:** Approved {approved} evidence-grounded rewrite(s) · "
                    f"Blocked {blocked} unverified claim(s) ({reasons})."
                )
                if placeholder_count > 0:
                    msg += f" Preserved {placeholder_count} qualitative statement(s) with `[Add verified metric]` placeholders."
                st.info(msg)
            else:
                st.success(f"🛡️ **Truth-Shield Verification:** Approved {approved} grounded rewrite(s) · 0 fabricated claims detected.")
        else:
            st.info("🛡️ **Truth-Shield Verification:** AI rewrite verification was not run for this result. Deterministic scoring uses extracted resume evidence; review recommendations before using them.")

        if m.get("fit_summary"):
            st.info(f"**Evidence-Verified Fit Summary:** {m['fit_summary']}")

        if m.get("bullet_rewrites"):
            st.markdown("#### ✏️ Evidence-Grounded Bullet Suggestions")
            st.caption("Verified resume facts are shown separately from suggested wording; never replace `[Add verified metric]` without documented proof.")
            for rw in m["bullet_rewrites"]:
                with st.expander(f"Improvement Area: {rw.get('original_theme', 'Bullet')}", expanded=True):
                    verified_claims = rw.get("verified_claims") or []
                    if verified_claims:
                        st.markdown("**✅ Verified Claims from Resume:**")
                        for claim in verified_claims:
                            st.markdown(f"- {claim}")
                    else:
                        st.caption("**✅ Verified Claims from Resume:** Grounded in extracted resume phrasing.")
                    status_label = (
                        "Suggested Wording (Qualitative — Metric Needed)"
                        if rw.get("verification_status") == "qualitative_with_metric_placeholder"
                        else "Suggested Wording (Verified Against Resume)"
                    )
                    st.markdown(f"**✍️ {status_label}:** `{rw.get('suggested_rewrite', '')}`")
                    if rw.get("missing_evidence_prompt"):
                        st.warning(f"📊 **Evidence Request:** {rw['missing_evidence_prompt']}")
                    st.caption(f"**Why this works:** {rw.get('justification', '')}")

        # Actionable Recommendations
        st.markdown("#### 📋 ATS Recommendations")
        for rec in m.get("recommendations", []):
            st.info(rec)

    # Persisted match history for the selected candidate.
    st.divider()
    st.subheader("🕒 Recent Job Match History")
    recent_matches = db.list_job_matches(visitor_id, limit=10)
    candidate_matches = [item for item in recent_matches if item.get("resume_id") == selected_resume_id]
    if candidate_matches:
        history_df = pd.DataFrame(candidate_matches)
        st.dataframe(history_df, width="stretch", hide_index=True)
    else:
        st.caption("No saved job matches are available for this resume yet.")


# ==============================================================================
# 4. INTERVIEW COACH
# ==============================================================================
elif nav_selection == "🎤 Interview Coach":
    st.header("🎤 Interview Coach")
    st.caption("Practice realistic behavioral (STAR) and technical questions. Receive instant scoring on relevance, clarity, and completeness.")

    col_role, col_count = st.columns([3, 1])
    with col_role:
        target_role = st.selectbox(
            "Select Target Role",
            [
                "Backend Engineer",
                "Full Stack Developer",
                "Data Scientist / ML Engineer",
                "DevOps / Cloud Engineer",
                "Data Analyst",
                "Supply Chain Analyst",
                "Business Analyst",
                "Custom Position",
            ],
            index=0,
        )
        if target_role == "Custom Position":
            target_role = st.text_input("Enter Custom Position Title", "Data Analyst – Supply Chain Analytics")

    with col_count:
        q_count = st.number_input("Question Count", min_value=1, max_value=5, value=3)

    coach = InterviewCoach(st.session_state.gemini_service)

    if st.button("🎲 Generate Interview Questions", width="stretch"):
        active_skills = []
        if st.session_state.active_resume_data:
            active_skills = st.session_state.active_resume_data.get("skills", [])

        with st.spinner("Generating role-specific interview simulation..."):
            questions = coach.get_questions_for_role(target_role, skills=active_skills, count=q_count)
            st.session_state.current_interview_questions = questions
            st.session_state.current_interview_answers = {}
            st.session_state.current_interview_evaluations = {}
            st.session_state.current_interview_evaluated_answers = {}
            # A newly generated interview is a new saveable session, even if
            # the provider happens to return identical questions.
            st.session_state.pop("saved_interview_fingerprint", None)
            st.session_state.pop("saved_interview_session_id", None)
            st.session_state.pop("saved_interview_score", None)
            for answer_index in range(5):
                st.session_state.pop(f"ans_{answer_index}", None)

    if "current_interview_questions" in st.session_state:
        questions = st.session_state.current_interview_questions
        st.divider()

        st.subheader(f"Session Questions: {target_role}")

        for idx, q in enumerate(questions):
            st.markdown(f"### Question {idx + 1}: *{q.get('type', 'General')}*")
            st.markdown(f"**{q.get('question')}**")
            if q.get("context"):
                st.caption(f"💡 *Interviewer Context:* {q.get('context')}")

            # Answer input
            ans_key = f"ans_{idx}"
            user_ans = st.text_area(
                f"Your Answer to Question {idx + 1}",
                key=ans_key,
                height=150,
                placeholder="Structure your answer using Context/Situation, Action taken, and Measurable Results...",
            )

            col_eval, _ = st.columns([1, 3])
            with col_eval:
                eval_btn = st.button(f"Submit & Evaluate Q{idx + 1}", key=f"btn_eval_{idx}")

            if eval_btn and user_ans.strip():
                with st.spinner("Evaluating your answer against professional interview rubric..."):
                    evaluation = coach.evaluate_answer(q.get("question"), user_ans, role=target_role)
                    st.session_state.current_interview_evaluations[idx] = evaluation
                    st.session_state.current_interview_evaluated_answers[idx] = user_ans

            # Display evaluation for this question if available
            if idx in st.session_state.get("current_interview_evaluations", {}):
                ev = st.session_state.current_interview_evaluations[idx]
                st.markdown(
                    f"<div class='metric-card' style='margin-top:10px;'>"
                    f"<h4>Assessment Score: {html.escape(str(ev.get('overall_score', 0)))}/100</h4>"
                    f"</div>",
                    unsafe_allow_html=True,
                )

                c1, c2, c3 = st.columns(3)
                c1.metric("Relevance", f"{ev.get('relevance_score', 0)}%")
                c2.metric("Clarity", f"{ev.get('clarity_score', 0)}%")
                c3.metric("Completeness", f"{ev.get('completeness_score', 0)}%")

                # STAR analysis
                star = ev.get("star_analysis", {})
                st.caption("STAR indicators show whether each element was detected; the completeness score separately evaluates how clearly and sufficiently the answer develops those elements.")
                st.markdown(
                    f"**STAR Elements Detected:** "
                    f"{'✅' if star.get('situation') else '❌'} Situation | "
                    f"{'✅' if star.get('task') else '❌'} Task | "
                    f"{'✅' if star.get('action') else '❌'} Action | "
                    f"{'✅' if star.get('result') else '❌'} Result"
                )

                if ev.get("feedback"):
                    st.markdown("**Coach Feedback:**")
                    for fb in ev["feedback"]:
                        st.info(fb)

                if ev.get("model_answer_summary"):
                    st.success(f"**Ideal Response Approach:** {ev['model_answer_summary']}")

            st.divider()

        # Save only a fully answered and evaluated interview snapshot.
        evals = st.session_state.get("current_interview_evaluations", {})
        answer_snapshot = {
            str(idx): st.session_state.get(f"ans_{idx}", "")
            for idx in range(len(questions))
        }
        evaluated_answers = st.session_state.get("current_interview_evaluated_answers", {})
        completed = InterviewCoach.is_interview_complete(questions, answer_snapshot, evals, evaluated_answers)
        evaluated_count = sum(
            1 for idx in range(len(questions))
            if (str(idx) in evals or idx in evals)
            and answer_snapshot.get(str(idx), "").strip()
            and evaluated_answers.get(str(idx), evaluated_answers.get(idx, "")).strip()
                == answer_snapshot.get(str(idx), "").strip()
        )
        total_questions = len(questions)
        st.caption(f"Interview progress: {evaluated_count}/{total_questions} answers evaluated.")
        if evals and not completed:
            st.info("This is a partial interview. Answer and evaluate every question before saving it as completed.")

        if completed:
            snapshot = {
                "role": target_role,
                "questions": questions,
                "answers": answer_snapshot,
                "evaluations": evals,
            }
            snapshot_fingerprint = hashlib.sha256(
                json.dumps(snapshot, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            already_saved = st.session_state.get("saved_interview_fingerprint") == snapshot_fingerprint
            if already_saved:
                st.success(
                    f"Completed interview already saved (ID #{st.session_state.saved_interview_session_id}) "
                    f"with overall score of {st.session_state.saved_interview_score}%."
                )
            if st.button(
                "💾 Save Completed Interview Session to Database",
                type="primary",
                disabled=already_saved,
            ):
                scores = [evals.get(str(idx), evals.get(idx, {})).get("overall_score", 0) for idx in range(total_questions)]
                avg_score = round(sum(scores) / total_questions, 1)
                sess_id = db.save_interview_session(
                    user_id=visitor_id,
                    resume_id=_persisted_resume_id(st.session_state.active_resume_id),
                    target_role=target_role,
                    session_data={
                        "questions": questions,
                        "answers": answer_snapshot,
                        "evaluations": evals,
                    },
                    overall_score=avg_score,
                )
                st.session_state.saved_interview_fingerprint = snapshot_fingerprint
                st.session_state.saved_interview_session_id = sess_id
                st.session_state.saved_interview_score = avg_score
                st.success(f"Completed interview saved successfully (ID #{sess_id}) with overall score of {avg_score}%!")


# ==============================================================================
# 5. CAREER ROADMAP
# ==============================================================================
elif nav_selection == "🗺️ Career Roadmap":
    st.header("🗺️ Career Roadmap & Velocity Planner")
    st.caption("Choose a target role, compare it with the selected candidate's resume evidence, and build prioritized learning milestones.")

    col_target, col_months = st.columns([3, 1])
    with col_target:
        target_role = st.selectbox(
            "Select Target Role to Benchmark",
            [
                "Senior Backend Engineer",
                "AI / Machine Learning Engineer",
                "Cloud & DevOps Architect",
                "Data Analyst / Business Intelligence",
                "Supply Chain Analyst / Operations Analytics",
                "Data Engineer",
                "Full Stack Developer",
                "Custom Role",
            ],
            index=0,
        )
        if target_role == "Custom Role":
            target_role = st.text_input("Enter Target Role", "Data Analyst – Supply Chain Analytics")

    with col_months:
        timeline_months = st.selectbox("Target Horizon", [3, 6, 12], index=1)

    # Candidate Resume Profile Selection & Personalization
    st.markdown("### 👤 Candidate Profile & Skills Baseline")
    saved_resumes = db.list_resumes(visitor_id)

    # Build options dictionary: saved database resumes + demonstration profile
    resume_options = {}
    for r in saved_resumes:
        resume_options[r["id"]] = f"#{r['id']} - {r['candidate_name']} ({r['filename']}) — {str(r.get('created_at', ''))[:16]}"

    DEMO_KEY = "demo_profile"
    resume_options[DEMO_KEY] = "🚀 Demonstration Profile (Alex Morgan — Cloud & Data Engineer)"

    CUSTOM_KEY = "custom_profile"
    resume_options[CUSTOM_KEY] = "✍️ Custom Candidate Profile (Manual Entry)"
    option_keys = list(resume_options.keys())

    # Determine default selection index
    default_idx = 0
    persisted_active_id = _persisted_resume_id(st.session_state.active_resume_id)
    if persisted_active_id in option_keys:
        default_idx = option_keys.index(persisted_active_id)
    elif st.session_state.get("active_resume_is_demo") and DEMO_KEY in option_keys:
        default_idx = option_keys.index(DEMO_KEY)
    elif saved_resumes:
        default_idx = 0
    elif DEMO_KEY in option_keys:
        default_idx = option_keys.index(DEMO_KEY)

    selected_key = st.selectbox(
        "Select Candidate Profile to Personalize Roadmap",
        options=option_keys,
        index=default_idx,
        format_func=lambda x: resume_options[x],
        key="roadmap_profile_selector",
    )

    current_skills = []
    candidate_context = ""
    candidate_name = "Candidate"
    resume_id_for_roadmap = None

    if selected_key == CUSTOM_KEY:
        st.info("Enter your own profile below. Only list skills and experience you can honestly demonstrate.")
        candidate_name = st.text_input("Candidate Name", value="", key="roadmap_custom_name", placeholder="Your name")
        current_role = st.text_input("Current Role", value="", key="roadmap_custom_current_role", placeholder="e.g., Analyst – Sourcing Transformation")
        experience_years = st.number_input("Years of Experience", min_value=0.0, max_value=50.0, value=3.0, step=0.5, key="roadmap_custom_experience_years")
        skills_text = st.text_area(
            "Existing Skills (comma-separated)",
            value="Excel, SQL, Python, Power BI, Tableau, Data Analysis, Sourcing Operations, Purchase Order Reporting, Inventory Analysis, Supplier Follow-up",
            height=100,
            key="roadmap_custom_skills",
            help="Edit this list. Remove anything you cannot confidently demonstrate.",
        )
        experience_context = st.text_area(
            "Relevant Experience & Projects (optional)",
            value="Worked in sourcing transformation and data operations, including PO backlog and ageing reports, PO cleanup, supplier follow-ups, inventory-related reporting, and operational performance analysis.",
            height=110,
            key="roadmap_custom_context",
        )
        current_skills = list(dict.fromkeys(s.strip() for s in skills_text.replace("\n", ",").split(",") if s.strip()))
        candidate_name = candidate_name.strip() or "Custom Candidate"
        candidate_context = (
            f"Current role: {current_role.strip() or 'Not provided'}. "
            f"Experience: {experience_years:g} years. "
            f"Relevant experience: {experience_context.strip() or 'Not provided'}."
        )
        st.success(f"**Loaded Profile:** {candidate_name} (Custom Profile)")
        st.caption(f"Existing skills supplied: {len(current_skills)}. These will be protected from being listed as skill gaps.")
        if current_skills:
            pills = " ".join([f"<span class='skill-pill pill-matched'>{html.escape(str(s))}</span>" for s in current_skills])
            st.markdown(pills, unsafe_allow_html=True)
    else:
        # Synchronize selected saved/demo profile without treating sentinel keys as resume IDs.
        if selected_key == DEMO_KEY:
            if (
                st.session_state.active_resume_id is not None
                or not st.session_state.get("active_resume_is_demo")
                or not st.session_state.active_resume_data
            ):
                st.session_state.active_resume_id = None
                st.session_state.active_resume_is_demo = True
                st.session_state.active_resume_data = {
                    "candidate_name": "Alex Morgan",
                    "email": "alex.morgan@example.com",
                    "skills": ["Python", "SQL", "Docker", "Kubernetes", "AWS", "PostgreSQL", "Redis", "CI/CD", "Terraform", "Go"],
                    "score": 85,
                }
                st.session_state.active_resume_text = "Alex Morgan Senior Cloud Engineer Python SQL Docker Kubernetes AWS PostgreSQL Redis CI/CD Terraform"
        elif (
            st.session_state.active_resume_id != selected_key
            or st.session_state.get("active_resume_is_demo")
            or not st.session_state.active_resume_data
        ):
            chosen = db.get_resume(visitor_id, selected_key)
            if chosen:
                st.session_state.active_resume_id = selected_key
                st.session_state.active_resume_is_demo = chosen.get("filename") in {"sample_resume.pdf", "sample_resume.docx"}
                st.session_state.active_resume_data = chosen.get("parsed_data", {})
                st.session_state.active_resume_text = chosen.get("raw_text", "")

        if st.session_state.active_resume_data:
            res_data = st.session_state.active_resume_data
            candidate_name = res_data.get("candidate_name") or "Candidate"
            experience_items = res_data.get("experience", [])
            current_role_label = next((str(item.get("role", "")).strip() for item in experience_items if isinstance(item, dict) and item.get("role")), "Not extracted")
            st.caption(f"**Current role extracted from resume:** {current_role_label}")
            current_skills = res_data.get("skills", [])
            # Build context only from facts extracted from the selected resume.
            experience_context_parts = [str(item.get("highlights", "")).strip() for item in experience_items if isinstance(item, dict) and item.get("highlights")]
            candidate_context = " ".join(part for part in [str(res_data.get("summary", "")).strip(), *experience_context_parts] if part)
            resume_id_for_roadmap = _persisted_resume_id(st.session_state.active_resume_id)
            profile_badge = f"ID #{resume_id_for_roadmap}" if resume_id_for_roadmap is not None else "Demo Profile"
            st.success(f"**Loaded Profile:** {candidate_name} ({profile_badge})")
            st.caption(f"**Target role:** {target_role}")
            if st.session_state.get("active_resume_is_demo"):
                st.warning("Synthetic demonstration profile — Alex Morgan is fictional. Its skills and experience are sample data, not a real candidate record.")
            if current_skills:
                st.write(f"**Verified Proven Skills ({len(current_skills)}):**")
                pills = " ".join([f"<span class='skill-pill pill-matched'>{html.escape(str(s))}</span>" for s in current_skills])
                st.markdown(pills, unsafe_allow_html=True)
                st.caption("✅ Proven skills will be respected and excluded from critical prerequisites.")
            else:
                st.caption("No specific skills extracted from this profile. Evaluating standard foundations.")
        else:
            st.caption("Evaluating against standard junior-to-mid foundation.")

    # Saved roadmap retrieval is explicit; never display a previous session-state
    # result as if it were generated for the currently selected profile/role.
    saved_roadmaps = db.list_career_roadmaps(visitor_id)
    saved_roadmap_options = [None] + [item["id"] for item in saved_roadmaps]
    saved_roadmap_labels = {
        item["id"]: (
            f"#{item['id']} — {item['target_role']} "
            f"({item['timeline_months']} months) — {str(item.get('created_at', ''))[:16]}"
        )
        for item in saved_roadmaps
    }
    selected_saved_roadmap = st.selectbox(
        "Load a Previously Saved Roadmap",
        options=saved_roadmap_options,
        format_func=lambda value: "Generate a new roadmap" if value is None else saved_roadmap_labels.get(value, f"Roadmap #{value}"),
        key="saved_roadmap_selector",
        help="Choose a saved roadmap to retrieve it from the database.",
    )
    if selected_saved_roadmap is not None:
        saved_record = db.get_career_roadmap(visitor_id, selected_saved_roadmap)
        if saved_record:
            st.session_state.current_roadmap = saved_record.get("roadmap_data", {})
            st.session_state.current_roadmap_id = selected_saved_roadmap
            st.session_state.current_roadmap_source = "database"
            st.success(f"Loaded saved roadmap #{selected_saved_roadmap} from the database.")
        else:
            st.session_state.pop("current_roadmap", None)
            st.session_state.pop("current_roadmap_id", None)
            st.warning("That saved roadmap could not be found in your active session.")

    roadmap_gen = CareerRoadmapGenerator(st.session_state.gemini_service)

    if st.button("🚀 Generate Career Roadmap", type="primary", width="stretch"):
        with st.spinner("Analyzing skill gaps and building milestone phases..."):
            try:
                roadmap = roadmap_gen.generate_roadmap(
                    current_skills=current_skills,
                    target_role=target_role,
                    timeline_months=timeline_months,
                    candidate_context=candidate_context,
                )
            except Exception as exc:
                # Keep roadmap generation available if the optional AI path fails.
                # Do not expose exception text because provider errors can contain sensitive data.
                st.warning(
                    "AI roadmap generation encountered an unexpected error. "
                    "A deterministic roadmap is being generated instead."
                )
                st.caption(f"Safe diagnostic: {type(exc).__name__}")
                roadmap = CareerRoadmapGenerator(None).generate_roadmap(
                    current_skills=current_skills,
                    target_role=target_role,
                    timeline_months=timeline_months,
                    candidate_context=candidate_context,
                )
            roadmap["candidate_profile"] = {
                "name": candidate_name,
                "source": "custom" if selected_key == CUSTOM_KEY else ("demo" if selected_key == DEMO_KEY else "saved_resume"),
                "current_skills": current_skills,
                "context": candidate_context,
            }

            # Custom/demo profiles have no persisted resume foreign key.
            rm_id = db.save_career_roadmap(
                user_id=visitor_id,
                resume_id=resume_id_for_roadmap,
                target_role=target_role,
                timeline_months=timeline_months,
                roadmap_data=roadmap,
            )

            st.session_state.current_roadmap = roadmap
            st.session_state.current_roadmap_id = rm_id
            st.session_state.current_roadmap_source = "new"
            st.success(f"Career roadmap generated and persisted (ID #{rm_id})!")

    # Display only a roadmap explicitly loaded from storage or generated in this run.
    if "current_roadmap" in st.session_state:
        rm = st.session_state.current_roadmap
        st.divider()
        profile_info = rm.get("candidate_profile", {})
        if profile_info:
            st.caption(
                f"Roadmap #{st.session_state.get('current_roadmap_id', '—')} · "
                f"Candidate: {profile_info.get('name', 'Candidate')} · "
                f"Profile source: {profile_info.get('source', 'unknown')}"
            )

        # Engine note
        if rm.get("is_ai_generated"):
            st.markdown(f"<div class='provider-badge-ai'>✨ {html.escape(str(rm.get('provider_note', '')))}</div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='provider-badge-fallback'>⚙️ {html.escape(str(rm.get('provider_note', '')))}</div>", unsafe_allow_html=True)

        if rm.get("strategic_overview"):
            st.markdown(f"*{rm['strategic_overview']}*")

        # Prioritized Learning Objectives
        st.subheader("🎯 Prioritized Learning Objectives")
        priors = rm.get("learning_priorities", {})

        col_p0, col_p1, col_p2 = st.columns(3)
        with col_p0:
            st.markdown("#### 🔴 P0: Critical Prerequisites")
            p0_items = priors.get("P0_Critical", [])
            if p0_items:
                pills = " ".join([f"<span class='skill-pill pill-priority-p0'>{html.escape(str(s))}</span>" for s in p0_items])
                st.markdown(pills, unsafe_allow_html=True)
            else:
                st.caption("All core prerequisites fulfilled!")

        with col_p1:
            st.markdown("#### 🟡 P1: High-Value Differentiators")
            p1_items = priors.get("P1_Important", [])
            if p1_items:
                pills = " ".join([f"<span class='skill-pill pill-priority-p1'>{html.escape(str(s))}</span>" for s in p1_items])
                st.markdown(pills, unsafe_allow_html=True)
            else:
                st.caption("No secondary priorities pending.")

        with col_p2:
            st.markdown("#### 🟢 P2: Specialized Niches")
            p2_items = priors.get("P2_Nice_To_Have", [])
            if p2_items:
                pills = " ".join([f"<span class='skill-pill pill-priority-p2'>{html.escape(str(s))}</span>" for s in p2_items])
                st.markdown(pills, unsafe_allow_html=True)
            else:
                st.caption("All niche competencies mastered.")

        st.markdown("<br>", unsafe_allow_html=True)

        # Milestone Roadmap
        st.subheader(f"📅 Actionable Development Milestones ({timeline_months} Months)")
        for m_idx, ms in enumerate(rm.get("milestones", [])):
            with st.expander(f"{ms.get('phase', f'Phase {m_idx + 1}')}: {ms.get('focus', '')}", expanded=True):
                st.markdown("**Action Items:**")
                for action in ms.get("action_items", []):
                    st.markdown(f"- [ ] {action}")

                if ms.get("capstone_project"):
                    st.info(f"🏆 **Capstone Project:** {ms['capstone_project']}")

        # Recommended Resources
        if rm.get("recommended_certifications_and_resources"):
            st.subheader("📚 Recommended Certifications & Resources")
            for res in rm["recommended_certifications_and_resources"]:
                st.markdown(f"- 📖 {res}")

# Refresh sidebar record counters so any save/delete in the current pass reflects immediately
render_sidebar_stats(sidebar_stats_placeholder)

# VibeForge submission attribution
st.divider()
st.caption("Built for Vibe Forge by Mohammad Kattubadi")
