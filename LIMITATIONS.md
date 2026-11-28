# CareerPilot AI - Known Limitations & Engineering Analysis

**Version:** 1.1.0  
**Date:** November 2026  
**Status:** Production-Ready MVP (Streamlit Community Cloud, Local & Containerized)

---

## 1. Document Parsing & OCR Scope
* **Text-Embedded Files Only:** The document parser uses `pymupdf` and `python-docx` for native text extraction. Scanned image-only PDFs (photographs or rasterized scans lacking an embedded text layer) are detected and rejected cleanly with a clear user-facing error rather than misparsed.
* **Complex Multi-Column Layouts:** Highly stylized multi-column PDFs with irregular reading orders may occasionally reorder line breaks during plain text extraction. Visual layout-aware parsing (`pymupdf4llm` or Vision LLM fallback) is scoped for v2.0.

---

## 2. Gemini API Quotas & Failover Engine
* **Rate Limits & Model Availability:** CareerPilot AI configures `gemini-3.5-flash` as primary with automatic failover to `gemini-3.5-flash-lite`, followed by a **clearly labelled deterministic heuristic engine** (`⚙️ Deterministic Fallback`).
* **Transparent Attribution:** Every evaluation surface displays its exact provider status badge so users and reviewers always know whether generative reasoning or deterministic rules generated the output.

---

## 3. Ethical Anti-Fabrication Guardrail ("Truth-Shield")
* **Fail-Closed Verification:** `JobMatcher._safe_ai_rewrites()` rejects AI-drafted bullet rewrites containing unsupported metrics, unit swaps, unverified tools/acronyms, employers, dates, qualifications, or ungrounded achievements.
* **Scope Limitation:** Strict lexical grounding means valid bullet rephrases that substitute unusual, non-synonymous domain vocabulary absent from the source resume may be conservatively filtered out rather than risking hallucinated claims.

---

## 4. SQLite Persistence & Ephemeral Cloud Storage
* **Concurrency & Container Restarts:** SQLite (`WAL` mode + foreign keys) provides zero-config portability. On ephemeral PaaS runners like Streamlit Community Cloud, local SQLite files reset across container cold starts; built-in sample resumes and job descriptions are generated dynamically in memory so cold starts remain immediately testable. For multi-tenant production scale, PostgreSQL is recommended for v2.0.

---

## 5. Deployment Status
* **Live Public Application:** Deployed on Streamlit Community Cloud at [https://careerpilot-ai-mohammad.streamlit.app/](https://careerpilot-ai-mohammad.streamlit.app/).
* **CI & Containerization:** Validated locally, via GitHub Actions across Python 3.11 / 3.12 / 3.13, and packaged with a tested `Dockerfile` and hardened `.streamlit/config.toml` (`maxUploadSize = 10`, `enableCORS = true`, `enableXsrfProtection = true`).
