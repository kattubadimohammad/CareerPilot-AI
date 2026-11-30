"""Tests for Job Matcher and ATS Optimizer."""
import pytest
from src.job_matcher import JobMatcher

SAMPLE_JOB_DESC = """
Position: Senior Backend Engineer
Company: Apex Cloud
Requirements:
- 5+ years of software engineering experience.
- Deep expertise in Python, FastAPI, and PostgreSQL.
- Strong hands-on experience with Docker, Kubernetes, and AWS (EC2, S3).
- Experience building event-driven systems using Kafka or Redis.
- Familiarity with CI/CD pipelines, Terraform, and Git.
Responsibilities:
- Build resilient microservices handling high transaction volume.
- Optimize database performance and implement caching strategies.
- Collaborate with frontend team and lead code reviews.
"""

SAMPLE_RESUME_TEXT = """
Alex Morgan
Senior Software Engineer
Skills: Python, FastAPI, Docker, PostgreSQL, Redis, Git, CI/CD
Experience: 6 years developing scalable web applications.
"""


def test_extract_job_skills():
    skills = JobMatcher.extract_job_skills(SAMPLE_JOB_DESC)
    assert "Python" in skills
    assert "FastAPI" in skills
    assert "Kubernetes" in skills
    assert "AWS" in skills
    assert "Docker" in skills
    assert "Kafka" in skills


def test_extract_ats_keywords():
    keywords = JobMatcher.extract_ats_keywords(SAMPLE_JOB_DESC, top_n=10)
    kw_names = [k for k, _ in keywords]
    assert any("microservices" in k or "experience" in k or "database" in k or "backend" in k for k in kw_names)


def test_calculate_explainable_score():
    resume_skills = ["Python", "FastAPI", "Docker", "PostgreSQL", "Redis", "Git", "CI/CD"]
    job_skills = JobMatcher.extract_job_skills(SAMPLE_JOB_DESC)

    scoring = JobMatcher.calculate_explainable_score(
        resume_skills=resume_skills,
        job_skills=job_skills,
        resume_text=SAMPLE_RESUME_TEXT,
        job_text=SAMPLE_JOB_DESC,
    )

    assert "overall_score" in scoring
    assert 40.0 <= scoring["overall_score"] <= 95.0
    assert "sub_scores" in scoring
    assert "skills_alignment" in scoring["sub_scores"]
    assert "ats_keyword_density" in scoring["sub_scores"]

    assert "Python" in scoring["matched_skills"]
    assert "FastAPI" in scoring["matched_skills"]
    assert "Kubernetes" in scoring["missing_skills"]
    assert "AWS" in scoring["missing_skills"]


def test_match_resume_to_job_pipeline():
    matcher = JobMatcher()
    result = matcher.match_resume_to_job(
        resume_text=SAMPLE_RESUME_TEXT,
        resume_skills=["Python", "FastAPI", "Docker"],
        job_text=SAMPLE_JOB_DESC,
        job_title="Senior Backend Engineer",
    )

    assert result["job_title"] == "Senior Backend Engineer"
    assert result["overall_score"] > 0
    assert "ethical_notice" in result
    assert "ETHICAL ATS OPTIMIZATION GUARDRAIL" in result["ethical_notice"]
    assert len(result["recommendations"]) >= 2
    assert result["is_ai_generated"] is False


def test_skill_synonyms_match_resume_evidence():
    """Verify genuinely interchangeable synonyms produce direct matches."""
    score = JobMatcher.calculate_explainable_score(
        resume_skills=["PowerBI", "Inventory Control", "Vendor Performance", "Postgres"],
        job_skills=["Power BI", "Inventory Management", "Demand Forecasting", "Supplier Performance", "PostgreSQL"],
        resume_text="PowerBI dashboards, Inventory Control, Demand Planning, Vendor Performance, Postgres.",
        job_text="Power BI, Inventory Management, Demand Forecasting, Supplier Performance, PostgreSQL",
    )
    assert score["matched_skills"] == [
        "Power BI",
        "Inventory Management",
        "Demand Forecasting",
        "Supplier Performance",
        "PostgreSQL",
    ]
    assert score["partially_matched_skills"] == []
    assert score["missing_skills"] == []


def test_related_skills_are_partial_not_direct_matches():
    """Verify related tools, concepts, metrics, and sub-skills classify as partial rather than direct matches."""
    score = JobMatcher.calculate_explainable_score(
        resume_skills=["Tableau", "Replenishment Planning", "SOH", "DOH", "Fill Rate", "Sourcing", "Excel"],
        job_skills=[
            "Business Intelligence",
            "Demand Forecasting",
            "Inventory Management",
            "Supplier Performance",
            "Procurement Analytics",
            "Advanced Excel",
        ],
        resume_text="Tableau dashboards, Replenishment Planning, SOH, DOH, Fill Rate KPIs, Sourcing, Excel.",
        job_text="Business Intelligence, Demand Forecasting, Inventory Management, Supplier Performance, Procurement Analytics, Advanced Excel",
        job_title="Supply Chain Analyst",
    )
    assert score["matched_skills"] == []
    assert set(score["partially_matched_skills"]) == {
        "Business Intelligence",
        "Demand Forecasting",
        "Inventory Management",
        "Supplier Performance",
        "Procurement Analytics",
        "Advanced Excel",
    }
    assert score["sub_scores"]["skills_alignment"] == 50.0


def test_behavioral_evidence_is_partial_not_full_match():
    score = JobMatcher.calculate_explainable_score(
        resume_skills=[],
        job_skills=["Communication", "Leadership"],
        resume_text="Coordinated with stakeholders and collaborated across teams.",
        job_text="Communication and Leadership required.",
        job_title="Analyst",
    )
    assert "Communication" in score["partially_matched_skills"]
    assert "Leadership" in score["missing_skills"]
    assert score["partial_skills_count"] == 1


def test_short_ats_terms_are_retained_and_stopwords_excluded():
    keywords = dict(JobMatcher.extract_ats_keywords("PO lifecycle, BI tools, AI and ML. PO reporting.", top_n=20))
    assert keywords["po"] == 2
    assert "bi" in keywords
    assert "ai" in keywords
    assert "ml" in keywords
    assert "and" not in keywords


def test_seniority_uses_explicit_job_title_not_body_mentions():
    junior = JobMatcher.calculate_explainable_score(
        resume_skills=[], job_skills=[], resume_text="Analyst with 2 years experience.",
        job_text="The analyst reports to a senior manager.", job_title="Data Analyst"
    )
    senior = JobMatcher.calculate_explainable_score(
        resume_skills=[], job_skills=[], resume_text="Analyst with 2 years experience.",
        job_text="The role works with multiple teams.", job_title="Senior Data Analyst"
    )
    assert junior["sub_scores"]["seniority_experience_alignment"] == 90.0
    assert senior["sub_scores"]["seniority_experience_alignment"] == 75.0


def test_seniority_years_gap_is_reflected_when_available():
    score = JobMatcher.calculate_explainable_score(
        resume_skills=[], job_skills=[], resume_text="2 years of experience.",
        job_text="Requires 5+ years of experience.", job_title="Senior Analyst"
    )
    assert score["required_years_experience"] == 5
    assert score["candidate_years_experience"] == 2
    assert score["sub_scores"]["seniority_experience_alignment"] == 75.0


def test_senior_resume_title_does_not_override_experience_gap():
    """Verify a senior resume title is still penalized when stated years fall below the JD requirement."""
    underqualified = JobMatcher.calculate_explainable_score(
        resume_skills=[],
        job_skills=[],
        resume_text="Senior Data Engineer with 2 years of analytics experience.",
        job_text="Requires 8+ years of data engineering experience.",
        job_title="Senior Data Engineer",
    )
    assert underqualified["required_years_experience"] == 8
    assert underqualified["candidate_years_experience"] == 2
    assert underqualified["sub_scores"]["seniority_experience_alignment"] == 60.0

    qualified = JobMatcher.calculate_explainable_score(
        resume_skills=[],
        job_skills=[],
        resume_text="Senior Data Engineer with 8 years of data engineering experience.",
        job_text="Requires 8+ years of experience.",
        job_title="Senior Data Engineer",
    )
    assert qualified["sub_scores"]["seniority_experience_alignment"] == 95.0

    no_years_info = JobMatcher.calculate_explainable_score(
        resume_skills=[],
        job_skills=[],
        resume_text="Senior Data Engineer leading cloud data systems.",
        job_text="Senior Data Engineer managing enterprise pipelines.",
        job_title="Senior Data Engineer",
    )
    assert no_years_info["sub_scores"]["seniority_experience_alignment"] == 95.0


def test_ai_rewrite_guard_rejects_unsupported_metrics_and_tools():
    rewrites = [
        {"original_theme": "Impact", "suggested_rewrite": "Improved output by 40%.", "justification": "Metric"},
        {"original_theme": "Tools", "suggested_rewrite": "Built pipelines using Kubernetes.", "justification": "Tool"},
        {"original_theme": "Supported", "suggested_rewrite": "Analyzed data using SQL.", "justification": "Supported tool"},
    ]
    safe = JobMatcher._safe_ai_rewrites(rewrites, "Analyzed data using SQL.")
    assert len(safe) == 1
    assert "SQL" in safe[0]["suggested_rewrite"]


def test_no_job_skills_uses_neutral_skill_alignment_and_score_is_bounded():
    score = JobMatcher.calculate_explainable_score(
        resume_skills=[], job_skills=[], resume_text="", job_text="",
        job_title="Analyst"
    )
    assert score["sub_scores"]["skills_alignment"] == 70.0
    assert 0.0 <= score["overall_score"] <= 100.0


def test_job_matcher_clear_jd_button_apptest():
    """Verify Clear JD sits beside Load Sample JD and clears the job description safely."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    # Seed active session state from another workflow to verify Clear JD doesn't disturb it
    at.session_state["active_resume_data"] = {"candidate_name": "Alex Morgan", "skills": ["Python"]}
    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    assert not at.exception

    btn_labels = [b.label for b in at.button]
    assert "📋 Load Sample JD" in btn_labels
    assert "🧹 Clear JD" in btn_labels

    # 1. Enter custom JD manually and clear it
    at.text_area[0].set_value("Custom Supply Chain Analyst Job Description").run()
    assert not at.exception
    assert at.text_area[0].value == "Custom Supply Chain Analyst Job Description"
    assert at.session_state["cached_jd_text"] == "Custom Supply Chain Analyst Job Description"

    clear_btn = next(b for b in at.button if b.label == "🧹 Clear JD")
    clear_btn.click().run()
    assert not at.exception
    assert at.text_area[0].value == ""
    assert at.session_state["cached_jd_text"] == ""

    # 2. Verify cached_jd_text populated in session state also clears cleanly
    at.session_state["cached_jd_text"] = "Cached Sample JD Content"
    at.session_state["job_description_input"] = "Cached Sample JD Content"
    at.run()
    assert at.text_area[0].value == "Cached Sample JD Content"

    clear_btn = next(b for b in at.button if b.label == "🧹 Clear JD")
    clear_btn.click().run()
    assert not at.exception
    assert at.text_area[0].value == ""
    assert at.session_state["cached_jd_text"] == ""

    # 3. Navigate away and back to verify cleared state persists and other workflow state stays intact
    at.sidebar.radio[0].set_value("📊 Executive Dashboard").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    assert not at.exception
    assert at.text_area[0].value == ""
    assert at.session_state["active_resume_data"]["candidate_name"] == "Alex Morgan"


def test_job_title_detection_explicit_inferred_and_missing():
    """Verify explicit, JD-labeled, inferred, and missing job titles do not get blocked by default placeholder."""
    matcher = JobMatcher()

    # 1. Explicit passed title always takes precedence over JD body or label
    explicit = JobMatcher._resolve_job_title("Title: Senior Director\nRequirements: SQL", "Data Analyst")
    assert explicit == "Data Analyst"

    # 2. Default 'Target Position' must NOT block extraction of explicit JD title labels (e.g. Title:, Position:)
    jd_labeled = "Title: Senior Supply Chain Analyst\nCompany: Global Retail\nRequires Python, SQL."
    res_labeled = matcher.match_resume_to_job("Analyst with 2 years of experience. Python SQL.", ["Python", "SQL"], jd_labeled)
    assert res_labeled["job_title"] == "Senior Supply Chain Analyst"
    assert res_labeled["job_title_used_for_seniority"] == "Senior Supply Chain Analyst"
    assert res_labeled["sub_scores"]["seniority_experience_alignment"] == 75.0

    # 3. Inferred from standalone heading or hiring phrase when placeholder is used
    jd_heading = "# Lead Data Engineer\nCompany: Cloud Data Inc.\nRequires Python and SQL."
    assert JobMatcher._resolve_job_title(jd_heading, "Target Position") == "Lead Data Engineer"

    jd_hiring = "We are seeking a Principal Analytics Engineer to build scalable ETL workflows."
    assert JobMatcher._resolve_job_title(jd_hiring, "Target Position") == "Principal Analytics Engineer"

    # 4. Missing title: body mentions ('reports to senior manager') must NOT trigger false seniority
    jd_missing = "The analyst reports to a senior manager.\nRequirements: Python, SQL."
    res_missing = matcher.match_resume_to_job("Analyst with Python and SQL.", ["Python", "SQL"], jd_missing)
    assert res_missing["job_title"] == "Target Position"
    assert res_missing["job_title_used_for_seniority"] == ""
    assert res_missing["sub_scores"]["seniority_experience_alignment"] == 90.0


def test_safe_ai_rewrites_rejects_all_unsupported_claim_categories():
    """Ensure fail-closed validation rejects unsupported tools, employers, qualifications, dates, metrics, and achievements."""
    resume = (
        "Data Operations Analyst at Flipkart (Sep 2024 - Sep 2026).\n"
        "Built MIS reports and KPI dashboards using Advanced Excel and SQL across 16+ product verticals, "
        "improving Instock availability to 98% and reducing stockouts by 25%. "
        "Managed inventory for 25 units in pilot testing."
    )

    unsupported_rewrites = [
        # Unsupported tools (in-taxonomy and out-of-taxonomy)
        {"original_theme": "Tool1", "suggested_rewrite": "Built Snowflake and Looker dashboards using SQL.", "justification": "t"},
        {"original_theme": "Tool2", "suggested_rewrite": "Orchestrated SAP HANA procurement workflows using Excel.", "justification": "t"},
        # Unsupported employers
        {"original_theme": "Emp1", "suggested_rewrite": "Built SQL dashboards at Amazon Logistics.", "justification": "e"},
        {"original_theme": "Emp2", "suggested_rewrite": "Supported KPI reporting for Horizon Systems Inc.", "justification": "e"},
        # Unsupported qualifications / credentials
        {"original_theme": "Qual1", "suggested_rewrite": "Applied PMP certification to build KPI dashboards using SQL.", "justification": "q"},
        {"original_theme": "Qual2", "suggested_rewrite": "MBA graduate who built SQL KPI dashboards.", "justification": "q"},
        {"original_theme": "Qual3", "suggested_rewrite": "AWS Certified analyst maintaining Excel reports.", "justification": "q"},
        # Unsupported dates / durations
        {"original_theme": "Date1", "suggested_rewrite": "Built SQL KPI dashboards from January 2019 to December 2020.", "justification": "d"},
        {"original_theme": "Date2", "suggested_rewrite": "Delivered Q4 Excel dashboards for Flipkart.", "justification": "d"},
        {"original_theme": "Date3", "suggested_rewrite": "Built SQL dashboards over 5 years.", "justification": "d"},
        # Unsupported metrics / scale mismatches
        {"original_theme": "Met1", "suggested_rewrite": "Reduced stockouts by 45% using SQL.", "justification": "m"},
        {"original_theme": "Met2", "suggested_rewrite": "Managed 25% growth across pilot testing.", "justification": "m"},  # 25 units != 25%
        {"original_theme": "Met3", "suggested_rewrite": "Managed 16+ engineers using Advanced Excel.", "justification": "m"},  # 16+ verticals != engineers
        {"original_theme": "Met4", "suggested_rewrite": "Doubled Instock availability using SQL.", "justification": "m"},
        # Unsupported achievements / lowercase fabrication
        {"original_theme": "Ach1", "suggested_rewrite": "Negotiated supplier contracts achieving revenue savings using SQL.", "justification": "a"},
        {"original_theme": "Ach2", "suggested_rewrite": "Led global enterprise cost transformation with Advanced Excel.", "justification": "a"},
    ]

    filtered = JobMatcher._safe_ai_rewrites(unsupported_rewrites, resume)
    assert filtered == []


def test_safe_ai_rewrites_preserves_fully_grounded_rewrites():
    """Verify faithful rewrites using only resume-verified facts, tools, employers, and metrics pass."""
    resume = (
        "Data Operations Analyst at Flipkart (Sep 2024 - Sep 2026).\n"
        "Built MIS reports and KPI dashboards using Advanced Excel and SQL across 16+ product verticals, "
        "improving Instock availability to 98% and reducing stockouts by 25%."
    )
    faithful_rewrites = [
        {
            "original_theme": "Inventory KPI Reporting",
            "suggested_rewrite": "Built MIS reports and KPI dashboards at Flipkart using Advanced Excel and SQL across 16+ product verticals, improving Instock availability to 98% and reducing stockouts by 25%.",
            "justification": "Highlights verified KPI impact and tools.",
        }
    ]
    filtered = JobMatcher._safe_ai_rewrites(faithful_rewrites, resume)
    assert len(filtered) == 1
    assert "98%" in filtered[0]["suggested_rewrite"]
    assert "Flipkart" in filtered[0]["suggested_rewrite"]


def test_safe_ai_rewrites_preserves_legitimate_variants_and_abbreviations():
    """Verify legitimate bullets with bullets, plural acronyms, morphological lemmas, slashes, and possessives pass."""
    resume = (
        "Data Operations Analyst at Flipkart (Sep 2024 - Sep 2026).\n"
        "Analyzed operational data with Python, SQL, CI/CD, and REST APIs. "
        "Built KPI dashboards and optimized workflows saving $120,000."
    )
    legitimate = [
        {
            "original_theme": "Morphological & Framing",
            "suggested_rewrite": "• Applied Python/SQL to analyze operational data with REST API.",
            "justification": "Morphological lemma + slash + singular API.",
        },
        {
            "original_theme": "Possessive & Acronym Plural",
            "suggested_rewrite": "Built KPIs dashboard at Flipkart's workflows using optimization for $120000.",
            "justification": "Plural acronym + possessive + comma normalization.",
        },
    ]
    filtered = JobMatcher._safe_ai_rewrites(legitimate, resume)
    assert len(filtered) == 2


def test_safe_ai_rewrites_blocks_strict_bypass_attempts_and_75pct_loopholes():
    """Ensure zero-tolerance grounding closes 75% padding, index-0 employers, alphanumeric tools, and unit swaps."""
    resume = (
        "Analyzed operational datasets using SQL and Excel across 16+ product verticals to monitor inventory and weekly reporting. "
        "Completed pilot in 30 days. Graduated 2020; certified project 2023."
    )
    bypasses = [
        # Long grounded bullet + 2 ungrounded words (previously passed >= 75% threshold)
        {"original_theme": "Padding", "suggested_rewrite": "Analyzed operational datasets using SQL and Excel across 16+ product verticals to monitor inventory, weekly reporting, and automated invoicing.", "justification": "75% pad"},
        # Ungrounded evaluative adjective
        {"original_theme": "Adj", "suggested_rewrite": "Analyzed datasets using accurate scalable SQL reporting.", "justification": "Adjective claim"},
        # Index-0 unsupported employer
        {"original_theme": "Idx0Emp", "suggested_rewrite": "Deloitte analyst analyzing datasets using SQL and Excel.", "justification": "Index 0 employer"},
        # Lowercase employer / lowercase unknown tool / alphanumeric tool code
        {"original_theme": "LowerEmp", "suggested_rewrite": "Analyzed operational datasets using SQL and Excel at amazon.", "justification": "Lowercase employer"},
        {"original_theme": "LowerTool", "suggested_rewrite": "Analyzed operational datasets using SQL, Excel, and duckdb.", "justification": "Lowercase tool"},
        {"original_theme": "Alnum", "suggested_rewrite": "Analyzed operational datasets using SQL, Excel, and s3.", "justification": "Alphanumeric code"},
        # Spelled numbers & swapped unit contexts
        {"original_theme": "Spelled", "suggested_rewrite": "Analyzed ten operational datasets using SQL.", "justification": "Spelled number"},
        {"original_theme": "UnitSwap", "suggested_rewrite": "Delivered 30 dashboards using SQL and Excel.", "justification": "30 days != 30 dashboards"},
        # Ambiguous month May & spliced year range
        {"original_theme": "MayDate", "suggested_rewrite": "Analyzed operational datasets in May using SQL.", "justification": "Month May"},
        {"original_theme": "SplicedDate", "suggested_rewrite": "Analyzed operational datasets 2020-2023 using SQL.", "justification": "Spliced range"},
    ]
    filtered = JobMatcher._safe_ai_rewrites(bypasses, resume)
    assert filtered == []


def test_job_matcher_title_inference_and_override_apptest():
    """Verify UI leaves Target Job Title blank by default, infers JD titles when empty, and preserves explicit titles."""
    from pathlib import Path
    import pymupdf
    from streamlit.testing.v1 import AppTest

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    # Build and upload a minimal valid PDF resume so Job Matcher has a candidate record in any CI environment
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "JORDAN TAYLOR\nData Analyst\nSkills: Python, SQL, Excel\nExperience: 2 years of experience.", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    at.sidebar.radio[0].set_value("📄 Resume Intelligence").run()
    at.file_uploader[0].upload("title_test_resume.pdf", pdf_bytes).run()
    assert not at.exception
    assert at.session_state.active_resume_id is not None

    # Navigate to Job Matcher & ATS
    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    assert not at.exception

    # 1. Confirm no misleading default title pre-filled
    title_input = next(ti for ti in at.text_input if "Target Job Title" in ti.label)
    assert title_input.value == ""
    assert "Senior Backend Cloud Engineer" not in title_input.value

    # 2. Blank title -> infer from pasted JD and persist resolved title
    at.text_area[0].set_value("Title: Supply Chain Analyst\nCompany: Retail Ops\nRequirements:\n- Python, SQL, and Excel.").run()
    run_btn = next(b for b in at.button if "Run Job & ATS Match" in b.label)
    run_btn.click().run()
    assert not at.exception

    latest_inferred = at.session_state["latest_match_result"]
    assert latest_inferred["job_title"] == "Supply Chain Analyst"
    assert latest_inferred["job_title_used_for_seniority"] == "Supply Chain Analyst"
    history_df = at.dataframe[0].value
    assert history_df.iloc[0]["job_title"] == "Supply Chain Analyst"

    # 3. Explicit title entered -> preserve explicit title in result and DB
    title_input = next(ti for ti in at.text_input if "Target Job Title" in ti.label)
    title_input.set_value("Senior Supply Chain Strategist").run()
    run_btn = next(b for b in at.button if "Run Job & ATS Match" in b.label)
    run_btn.click().run()
    assert not at.exception

    latest_explicit = at.session_state["latest_match_result"]
    assert latest_explicit["job_title"] == "Senior Supply Chain Strategist"
    assert latest_explicit["job_title_used_for_seniority"] == "Senior Supply Chain Strategist"
    history_df = at.dataframe[0].value
    assert history_df.iloc[0]["job_title"] == "Senior Supply Chain Strategist"


def test_truth_shield_audit_telemetry_reports_approved_and_blocked():
    """Verify match_resume_to_job surfaces non-sensitive Truth-Shield telemetry."""
    from unittest.mock import MagicMock

    mock_gemini = MagicMock()
    mock_gemini.is_configured.return_value = True
    mock_gemini.generate_json_response.return_value = (
        {
            "fit_summary": "Candidate aligns well on SQL and Python.",
            "recommended_bullet_rewrites": [
                {
                    "original_theme": "Grounded",
                    "suggested_rewrite": "Analyzed operational data using SQL and Python.",
                    "justification": "Grounded tools.",
                },
                {
                    "original_theme": "Hallucinated",
                    "suggested_rewrite": "Reduced costs by 45% using Snowflake at Amazon.",
                    "justification": "Fabricated claim.",
                },
            ],
            "ats_tactical_tips": ["Focus on measurable SQL outcomes."],
        },
        True,
        "✨ Generated with Gemini (gemini-3.5-flash)",
    )

    matcher = JobMatcher(gemini_service=mock_gemini)
    res = matcher.match_resume_to_job(
        resume_text="Analyzed operational data using SQL and Python.",
        resume_skills=["SQL", "Python"],
        job_text="Title: Data Analyst\nRequires SQL and Python.",
    )
    assert len(res["bullet_rewrites"]) == 1
    audit = res["rewrite_audit"]
    assert audit["mode"] == "ai_verified"
    assert audit["submitted"] == 2
    assert audit["approved"] == 1
    assert audit["blocked"] == 1
    assert "unverified_metric" in audit["blocked_reasons"]
    assert "Snowflake" not in str(res["bullet_rewrites"])
    assert "Amazon" not in str(audit)


def test_instant_demo_mode_clean_db_and_load_sample_jd_apptest(tmp_path, monkeypatch):
    """Verify Instant Demo Mode works on a clean empty DB and sidebar stats refresh live."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    clean_db_path = tmp_path / "clean_demo.db"
    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(clean_db_path))

    import app as career_app
    # Built-in sample assets must always load cleanly even without files on disk
    assert len(career_app.load_sample_text("sample_job.txt")) > 100
    assert len(career_app.load_sample_file("sample_resume.pdf")) > 100

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    assert not at.exception

    demo_btn = next((b for b in at.button if "Load Demo Profile & Sample JD" in b.label), None)
    assert demo_btn is not None
    demo_btn.click().run()
    assert not at.exception

    assert at.session_state.active_resume_id is not None
    assert len(at.text_area[0].value.strip()) > 100

    run_btn = next(b for b in at.button if "Run Job & ATS Match" in b.label)
    run_btn.click().run()
    assert not at.exception

    # Sidebar stored records counter should refresh immediately in the same pass
    sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
    assert "**Job Matches:** 1" in sidebar_md
    assert "**Resumes Saved:** 1" in sidebar_md


def test_all_five_modules_navigation_and_roadmap_pills_apptest(tmp_path, monkeypatch):
    """Smoke test all five Streamlit modules end-to-end and verify Career Roadmap pill CSS class."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "all_modules.db"))
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    # 1. Executive Dashboard: load sample resume
    load_dash_btn = next(b for b in at.button if "Load Sample Resume Now" in b.label)
    load_dash_btn.click().run()
    assert not at.exception
    assert at.session_state.active_resume_id is not None

    # 2. Resume Intelligence: loads and displays sample analysis cleanly
    at.sidebar.radio[0].set_value("📄 Resume Intelligence").run()
    assert not at.exception

    # 3. Job Matcher & ATS: Load Sample JD + Run match
    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    load_jd_btn = next(b for b in at.button if "Load Sample JD" in b.label)
    load_jd_btn.click().run()
    run_match_btn = next(b for b in at.button if "Run Job & ATS Match" in b.label)
    run_match_btn.click().run()
    assert not at.exception
    assert any(
        "Truth-Shield Verification" in c.value
        for c in list(at.caption) + list(at.info) + list(at.success)
    )

    # 4. Interview Coach: generate questions
    at.sidebar.radio[0].set_value("🎤 Interview Coach").run()
    gen_q_btn = next(b for b in at.button if "Generate Interview Questions" in b.label)
    gen_q_btn.click().run()
    assert not at.exception
    assert len(at.session_state.current_interview_questions) >= 1

    # 5. Career Roadmap: verify proven skill pills use pill-matched (not pill-match) & generate roadmap
    at.sidebar.radio[0].set_value("🗺️ Career Roadmap").run()
    assert not at.exception
    roadmap_html = " ".join(m.value for m in at.markdown)
    assert "pill-matched" in roadmap_html
    assert "pill-match'" not in roadmap_html and 'pill-match"' not in roadmap_html
    gen_rm_btn = next(b for b in at.button if "Generate Career Roadmap" in b.label)
    gen_rm_btn.click().run()
    assert not at.exception
    assert at.session_state.current_roadmap is not None


def test_truth_shield_blocks_fabricated_sla_numbers_and_preserves_qualitative_placeholder():
    """Verify unsupported 15M/99.99% SLA claims are blocked everywhere and qualitative wording gets [Add verified metric]."""
    from unittest.mock import MagicMock

    qualitative_resume = (
        "ALEX MORGAN\n"
        "Scalable applications handling millions of daily requests.\n"
        "Backend and microservices experience with Python and PostgreSQL."
    )
    mock_gemini = MagicMock()
    mock_gemini.is_configured.return_value = True
    mock_gemini.generate_json_response.return_value = (
        {
            "fit_summary": (
                "Strong Python fit. Designed distributed systems handling 15M daily requests with 99.99% uptime SLA."
            ),
            "recommended_bullet_rewrites": [
                {
                    "original_theme": "Distributed Scale",
                    "suggested_rewrite": (
                        "Designed and developed scalable distributed systems utilizing microservices architecture, "
                        "handling 15M daily requests with 99.99% uptime SLA."
                    ),
                    "justification": "Highlights system throughput.",
                }
            ],
            "ats_tactical_tips": [
                "Emphasize your 99.99% uptime SLA across microservices.",
                "Tailor microservices wording to mirror verified job terminology.",
            ],
        },
        True,
        "Generated with Gemini (gemini-3.5-flash)",
    )

    matcher = JobMatcher(gemini_service=mock_gemini)
    res = matcher.match_resume_to_job(
        resume_text=qualitative_resume,
        resume_skills=["Python", "Microservices", "PostgreSQL"],
        job_text="Title: Senior Backend Cloud Engineer\nRequires Python, Microservices, PostgreSQL.",
    )

    # Fabricated precise numbers & SLA terms must NOT appear in any returned output field
    combined_output = f"{res.get('fit_summary', '')} {res['bullet_rewrites']} {res['recommendations']}"
    assert "15M" not in combined_output
    assert "99.99%" not in combined_output
    assert "uptime SLA" not in combined_output

    # Audit telemetry records blocked hallucinated bullet + summary + tip
    audit = res["rewrite_audit"]
    assert audit["mode"] == "ai_verified"
    assert audit["approved"] == 0
    assert audit["blocked"] == 3
    assert "unverified_metric" in audit["blocked_reasons"]
    assert "summary:unverified_metric" in audit["blocked_reasons"]
    assert "tip:unverified_metric" in audit["blocked_reasons"]

    # Verified safe tip and sanitized summary remain
    assert "Strong Python fit." in res["fit_summary"]
    assert any("Tailor microservices wording" in rec for rec in res["recommendations"])

    # Supported qualitative resume claims preserved with [Add verified metric] placeholder & distinct verified claims
    assert len(res["bullet_rewrites"]) >= 1
    first = res["bullet_rewrites"][0]
    assert first["verification_status"] == "qualitative_with_metric_placeholder"
    assert "[Add verified metric]" in first["suggested_rewrite"]
    assert first["verified_claims"] == ["Scalable applications handling millions of daily requests."]
    assert "Provide verified" in first["missing_evidence_prompt"]


def test_truth_shield_blocks_sla_without_numbers_and_accepts_grounded_placeholder():
    """Verify SLA/uptime claims without numbers are blocked and grounded [Add verified metric] drafts pass."""
    resume = "Scalable applications handling millions of daily requests.\nBackend and microservices experience."
    drafts = [
        {
            "original_theme": "SLA Fabrication",
            "suggested_rewrite": "Managed high availability uptime SLA across backend microservices.",
            "justification": "sla",
        },
        {
            "original_theme": "Unsupported Achievement",
            "suggested_rewrite": "Handled enterprise distributed architecture transforming backend delivery.",
            "justification": "ach",
        },
        {
            "original_theme": "Verified Qualitative + Placeholder",
            "suggested_rewrite": "Scalable applications handling millions of daily requests — [Add verified metric].",
            "justification": "Preserves verified qualitative scale.",
        },
    ]

    safe, audit = JobMatcher._audit_ai_rewrites(drafts, resume)
    assert len(safe) == 1
    assert audit["submitted"] == 3
    assert audit["approved"] == 1
    assert audit["blocked"] == 2
    assert "unverified_sla" in audit["blocked_reasons"]
    assert "ungrounded_claim" in audit["blocked_reasons"]
    assert safe[0]["verification_status"] == "qualitative_with_metric_placeholder"
    assert "[Add verified metric]" in safe[0]["suggested_rewrite"]
    assert "Scalable applications handling millions of daily requests." in safe[0]["verified_claims"]


def test_job_matcher_ui_distinguishes_verified_claims_and_metric_placeholder_apptest(tmp_path, monkeypatch):
    """Verify Job Matcher UI separates Verified Claims from Suggested Wording and prompts for missing metrics."""
    from pathlib import Path
    import pymupdf
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("CAREERPILOT_DB_PATH", str(tmp_path / "truth_shield_ui.db"))
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "JORDAN LEE\nBackend Engineer\nScalable applications handling millions of daily requests.\nBackend and microservices experience with Python.",
        fontsize=10,
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    assert not at.exception

    at.sidebar.radio[0].set_value("📄 Resume Intelligence").run()
    at.file_uploader[0].upload("qualitative_resume.pdf", pdf_bytes).run()
    assert not at.exception

    at.sidebar.radio[0].set_value("🎯 Job Matcher & ATS").run()
    at.text_area[0].set_value("Title: Senior Backend Engineer\nRequires Python, Microservices.").run()
    next(b for b in at.button if "Run Job & ATS Match" in b.label).click().run()
    assert not at.exception

    rendered_md = " ".join(m.value for m in at.markdown)
    rendered_warnings = " ".join(w.value for w in at.warning)
    assert "Verified Claims from Resume:" in rendered_md
    assert "Suggested Wording (Qualitative — Metric Needed):" in rendered_md
    assert "[Add verified metric]" in rendered_md
    assert "Evidence Request:" in rendered_warnings

def test_audit_ai_summary_and_tips_rejects_unsupported_metrics_and_tools():
    """Block unsupported tools in summaries/tips and preserve existing metric checks."""
    resume = "Built backend services using Python and SQL."

    summary, tips, blocked = JobMatcher._audit_ai_summary_and_tips(
        "Experienced with Celery and 50M requests.",
        ["Use Snowflake for data processing.", "Continue using Python for backend work."],
        resume,
    )

    assert summary == ""
    assert tips == ["Continue using Python for backend work."]
    assert "summary:unverified_metric" in blocked
    assert "tip:unverified_tool" in blocked


def test_audit_ai_summary_and_tips_preserves_grounded_metrics_and_tools():
    """Allow tools and quantitative claims explicitly present in the source resume."""
    resume = (
        "Built data pipelines using Python, SQL, and Celery. "
        "Processed 15M requests daily."
    )

    summary, tips, blocked = JobMatcher._audit_ai_summary_and_tips(
        "Experienced with Celery and 15M requests daily.",
        ["Use Python and Celery for data processing."],
        resume,
    )

    assert summary == "Experienced with Celery and 15M requests daily."
    assert tips == ["Use Python and Celery for data processing."]
    assert blocked == []


def test_audit_ai_summary_and_tips_does_not_treat_with_tool_as_employer():
    """The phrase 'with Celery' must not trigger the capitalized-employer check."""
    resume = "Built data pipelines using Python, SQL, and Celery."

    summary, tips, blocked = JobMatcher._audit_ai_summary_and_tips(
        "Experienced with Celery and Python.",
        ["Use Celery with Python for data processing."],
        resume,
    )

    assert summary == "Experienced with Celery and Python."
    assert tips == ["Use Celery with Python for data processing."]
    assert blocked == []

    # Employer validation must still reject an unsupported company cue.
    summary, tips, blocked = JobMatcher._audit_ai_summary_and_tips(
        "Built reporting tools at Amazon.",
        [],
        resume,
    )
    assert summary == ""
    assert "summary:unverified_employer" in blocked

def test_ats_keywords_exclude_explicit_company_and_location_metadata():
    job_text = """Title: Senior Backend Cloud Engineer
Company: Horizon Cloud Innovations
Location: San Francisco
About Horizon Cloud Innovations:
We are hiring a Senior Backend Engineer to build Python services.
Required: Python, PostgreSQL, Docker, Kubernetes and AWS.
The engineer will maintain Python APIs and PostgreSQL systems.
"""
    keywords = dict(JobMatcher.extract_ats_keywords(job_text, top_n=30))

    assert "horizon" not in keywords
    assert "innovations" not in keywords
    assert "san" not in keywords
    assert "francisco" not in keywords
    assert "python" in keywords
    assert "postgresql" in keywords
    assert "cloud" in keywords

def test_ats_keywords_keep_real_body_terms_that_overlap_employer_name():
    job_text = """Title: Senior Backend Engineer
Company: Horizon Cloud Innovations
Location: San Francisco
About Horizon Cloud Innovations:
Build and operate cloud infrastructure for distributed backend services.
Required: Python, PostgreSQL, Docker and Kubernetes.
"""
    keywords = dict(JobMatcher.extract_ats_keywords(job_text, top_n=30))

    # Employer/location metadata must not leak into ATS ranking.
    assert "horizon" not in keywords
    assert "innovations" not in keywords
    assert "san" not in keywords
    assert "francisco" not in keywords

    # "Cloud" is a genuine body requirement despite also appearing in the employer name.
    assert "cloud" in keywords
