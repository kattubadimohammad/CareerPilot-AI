# CareerPilot AI 🚀
> **Your Career. Your Potential. Powered by AI — With Zero Fabrication.**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Streamlit%20Cloud-FF4B4B?style=for-the-badge&logo=streamlit)](https://careerpilot-ai-mohammad.streamlit.app/)
[![CI Test Suite](https://img.shields.io/badge/pytest-104%2B%20passed-brightgreen.svg)](tests/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)](https://www.python.org/)
[![Google GenAI](https://img.shields.io/badge/Gemini%20API-Failover%20Ready-orange.svg)](https://aistudio.google.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-purple.svg)](LICENSE)

**Live Application:** [https://careerpilot-ai-mohammad.streamlit.app/](https://careerpilot-ai-mohammad.streamlit.app/)  

## 📌 Portfolio & Project Walkthrough

- **Project case study:** [Read the CareerPilot AI case study](PROJECT_CASE_STUDY.md) — problem, core features, architecture, AI reliability, validation results, and learnings.
- **Live demo:** [Open CareerPilot AI](https://careerpilot-ai-mohammad.streamlit.app/)
- **Source code:** [Explore the GitHub repository](https://github.com/kattubadimohammad/CareerPilot-AI)

CareerPilot AI brings together four workflows: resume analysis, job matching, interview practice, and career roadmap planning.

**Competition Track:** VibeForge 2026 (Built by Mohammad Kattubadi)  
**2-Minute Video Pitch:** *Ready for recording using the structured live walkthrough — link to be attached prior to final form submission.*

CareerPilot AI is an evidence-backed, production-grade career acceleration platform built with Python and Streamlit. It analyzes PDF/DOCX resumes, benchmarks job fit transparently, enforces strict anti-fabrication AI guardrails, simulates role-calibrated STAR interviews, and generates personalized skill roadmaps.

---

## 🛠️ Built for VibeForge 2026: AI Engineering, Prompting & Guardrails

Rather than shipping an unverified LLM wrapper that invents fake keywords or credentials to inflate ATS scores, CareerPilot AI combines **Google Gemini** with **deterministic verification logic** steered through iterative human-in-the-loop audits:

1. **Multi-Stage Model Failover & Deterministic Continuity:**  
   Every AI workflow follows a strict availability hierarchy (`gemini-3.5-flash` $\rightarrow$ `gemini-3.5-flash-lite` $\rightarrow$ **Deterministic Rule-Based Engine**), explicitly labeling the active provider badge on every result (`✨ Generated with Gemini` vs. `⚙️ Deterministic Fallback`).
2. **Fail-Closed Anti-Fabrication Firewall ("Truth-Shield"):**  
   During adversarial prompt audits, we found that generic LLM bullet-rewrite prompts frequently invent metrics (`$500K savings`, `40% boost`), tools (`Kubernetes`, `Snowflake`), employers, dates, or certifications. `JobMatcher._safe_ai_rewrites()` inspects every Gemini bullet draft against the source resume and automatically blocks any claim introducing unverified numbers/units, acronyms, out-of-taxonomy tools, named employers, credentials, dates, or ungrounded achievement claims.
3. **Explainable Sub-Skill Precision & Partial Evidence:**  
   Instead of blind exact-string sets or misleading synonyms, CareerPilot AI separates genuinely interchangeable synonyms (`PowerBI` $\leftrightarrow$ `Power BI`) from related tools/metrics (`Tableau` $\rightarrow$ `Business Intelligence`, `SOH/DOH` $\rightarrow$ `Inventory Management`, stakeholder coordination $\rightarrow$ `Communication`), scoring partial evidence transparently at 50% weight with explicit reasoning.
4. **Prompt Security & Credential Hygiene:**  
   Untrusted resume and job description inputs are delimited via XML tags and HTML-escaped prior to rendering; API credentials load strictly from `st.secrets` or environment variables with automatic log redaction and zero exposed UI key inputs.

---

## 🌟 Key Features

### 1. 📄 Resume Intelligence
* **Validated PDF & DOCX Extraction:** Native text extraction with magic-byte validation, UTF-8 BOM tolerance for mobile PDF exports, and DOCX zip-bomb checks powered by `pymupdf` and `python-docx`.
* **Multi-Domain Skill Extraction:** Classifies software engineering, cloud/DevOps, data analytics, BI (`Power BI`, `Tableau`, `Advanced Excel`), and supply chain/procurement (`Inventory Management`, `Demand Forecasting`, `PO Lifecycle Management`, `SOH`/`DOH`) skills.
* **Impact & Strength Scoring:** Evaluates quantifiable business metrics (`%`, `$`, scale), action verb density, and structural clarity.

### 2. 🎯 Job Matcher & Explainable ATS Fit
* **Automatic Job Title Inference & Years Alignment:** Infers target titles directly from job descriptions when omitted while validating stated experience gaps—preventing inflated seniority scores even when candidates hold senior titles with insufficient years.
* **Explainable Weighted Formula:**
  * **Skills Alignment (55% weight):** Direct matches (`1.0`), partial related/behavioral evidence (`0.5`), missing (`0.0`).
  * **ATS Keyword Overlap (25% weight):** Frequency-ranked domain keywords retaining critical short acronyms (`PO`, `BI`, `AI`, `ML`).
  * **Seniority & Experience Alignment (20% weight):** Evaluated strictly against target role title and stated years.
* **Truth-Shield Bullet Audit & Persisted History:** Verifies optional Gemini rewrites against source evidence and displays historical match evaluations per candidate.

### 3. 🎤 Interactive Interview Coach
* **Role & Custom-Position Simulation:** Generates technical, analytical, and behavioral STAR questions tailored to Backend, Full Stack, Data Science, DevOps, Data Analyst, Supply Chain Analyst, and custom titles.
* **3-Dimensional Rubric:** Scores answers across **Relevance (0–100)**, **Clarity (0–100)**, and **Completeness (0–100)** with STAR component detection.

### 4. 🗺️ Personalized Career Roadmap & Velocity Planner
* **Candidate-Aware Skill Gap Analysis:** Excludes verified resume skills (including synonym matches) from critical gaps.
* **Prioritized P0/P1/P2 Milestones:** Builds 3, 6, or 12-month development plans with concrete action items and capstone projects.

### 5. 📊 Executive Dashboard & SQLite Persistence
* Unified SQLite database (`WAL` mode + foreign keys) persisting resumes, job matches, interview runs, and career roadmaps with GDPR/CCPA cascade deletion.

---

## 🏗️ Project Architecture

```text
careerpilot-ai/
├── .github/workflows/ci.yml   # GitHub Actions CI matrix (Python 3.11, 3.12, 3.13)
├── .streamlit/config.toml      # Security headers (CORS, XSRF, 10MB max upload)
├── assets/style.css            # Custom metric cards & pill badges
├── src/                        # Modular engine components
│   ├── database.py             # SQLite persistence & cascade cleanup
│   ├── document_parser.py      # PyMuPDF & python-docx parser with security checks
│   ├── gemini_service.py       # Google GenAI integration + failover + key redaction
│   ├── resume_analyzer.py      # Multi-domain taxonomy & scoring engine
│   ├── job_matcher.py          # Explainable matcher + Truth-Shield rewrite guard
│   ├── interview_coach.py      # Domain-aware question generator & STAR rubric
│   └── career_roadmap.py       # Personalized P0/P1/P2 roadmap builder
├── tests/                      # Automated pytest & Streamlit AppTest suite
├── app.py                      # Main Streamlit application & Instant Demo flow
├── requirements.txt            # Dependency manifest
├── LIMITATIONS.md              # Engineering trade-offs & known limitations
└── README.md                   # Documentation
```

---

## 🚀 Quick Start & Installation

### 1. Prerequisites
* Python 3.11, 3.12, or 3.13

### 2. Setup Environment
```bash
git clone https://github.com/kattubadimohammad/CareerPilot-AI.git
cd CareerPilot-AI
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Gemini API (Optional)
CareerPilot AI works standalone in **Deterministic Fallback Mode** out of the box (and ships with built-in instant sample resumes & job descriptions for zero-friction evaluation). To enable Gemini enrichment:
```bash
cp .env.example .env
# Add GEMINI_API_KEY="AIza..." (or configure via Streamlit Community Cloud Secrets)
```

### 4. Run Locally or via Docker
```bash
streamlit run app.py
# Or using Docker:
docker build -t careerpilot-ai .
docker run -p 8501:8501 -e GEMINI_API_KEY="your_key" careerpilot-ai
```

---

## 🧪 Automated Test Suite

CareerPilot AI includes **104+ automated unit, security, and Streamlit `AppTest` UI tests** across Python 3.11, 3.12, and 3.13:

```bash
python -m pytest tests/ -v
```

Coverage includes:
- Document parsing, UTF-8 BOM handling, magic-byte validation, and DOCX zip-bomb defense
- Multi-domain job matching, synonym vs. partial-evidence precision, title inference, and seniority gap scoring
- Fail-closed AI rewrite verification blocking unsupported metrics, tools, employers, qualifications, dates, and achievements
- Secret source diagnostics, key scrubbing, and absence of exposed UI key fields
- End-to-end Streamlit `AppTest` workflows (Resume upload, Clear JD, Instant Demo, Career Roadmap selector)

---

## 📄 License
This project is licensed under the MIT License.
