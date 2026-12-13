# CareerPilot AI
### Your Career. Your Potential. Powered by AI.

**Project type:** AI-powered career assistant  
**Category:** AI & Productivity  
**Role:** Solo developer  
**Technologies:** Python, Streamlit, Google Gemini, database-backed storage, Git, GitHub Actions

- **GitHub:** https://github.com/kattubadimohammad/CareerPilot-AI
- **Live demo:** https://careerpilot-ai-mohammad.streamlit.app/

---

## 1. Project overview

CareerPilot AI is an AI-powered career assistant designed to help job seekers understand their professional profiles, evaluate job compatibility, prepare for interviews, and build structured career development plans.

The application combines deterministic analysis with Google Gemini to provide career insights and actionable recommendations through a single interface.

## 2. Problem statement

Job seekers often rely on separate tools for resume evaluation, ATS optimization, interview preparation, and career planning. This can create fragmented workflows and make it harder to translate skill gaps into practical development actions.

CareerPilot AI brings these workflows together in one application.

## 3. Core features

### Resume Intelligence
- Upload resumes in PDF or DOCX format.
- Extract and categorize skills.
- Generate a resume score and feedback.
- Identify strengths and improvement areas.

### Job Matcher & ATS
- Compare a resume with a job description.
- Identify matched and missing skills.
- Analyze ATS keyword overlap.
- Provide ethical resume optimization suggestions.

### Interview Coach
- Prepare role-specific behavioral and technical interview questions.
- Evaluate answers for relevance, clarity, and completeness.
- Provide actionable feedback.
- Save interview session history.

### Career Roadmap
- Identify skill gaps against a target role.
- Organize development priorities into P0, P1, and P2.
- Generate milestones, capstone ideas, and learning resources.

## 4. Technology and engineering

| Area | Technology / approach |
|---|---|
| Programming | Python |
| Application interface | Streamlit |
| Generative AI | Google Gemini |
| Data storage | Database-backed storage |
| Resume formats | PDF and DOCX |
| Version control | Git and GitHub |
| Continuous integration | GitHub Actions |
| Validation | Automated regression tests and manual workflow checks |

## 5. AI integration and reliability

CareerPilot AI integrates Google Gemini for AI-powered analysis and generation. The application has a configured primary model and fallback model, connection diagnostics, and API key handling through Streamlit Secrets.

During live validation, the primary model encountered a Google Free Tier quota limit. The application displayed a plain-English quota message, extracted the model and suggested retry interval from Google's error details, and successfully connected through the configured fallback model.

The API key value is not displayed in the application diagnostics.

## 6. Functional validation

The application was tested using the Alex Morgan demonstration profile.

| Validation | Observed result |
|---|---:|
| Resume score | 82/100 |
| Skills extracted | 30 |
| Job match score | 87.9% |
| Interview evaluation average | 83.5/100 |
| Career roadmap | Generated and restored |
| Saved resume loading | Successful |
| Dashboard record consistency | Confirmed |
| Gemini fallback connection | Successful |
| GitHub Actions CI after diagnostics update | Passed |

*These are observed results from a demonstration profile and functional checks. They are not independent performance benchmarks or evidence of production-scale readiness.*

## 7. Engineering improvements

Project improvements included:
- Saved resume selection and loading.
- Read-only dashboard resume consistency diagnostics.
- Clearer Gemini quota diagnostics and retry information.
- Automated regression checks through GitHub Actions.
- Validation of saved records and dashboard counts.

## 8. Challenges and learnings

**AI quota management:** Learned how provider-side quota restrictions affect model availability and validated fallback behavior.

**Data consistency:** Improved visibility into saved resume records and dashboard counts.

**Responsible AI:** Added grounded resume suggestions intended to reduce unsupported or fabricated candidate claims.

**Testing and reliability:** Used automated CI checks and manual end-to-end workflows to validate application behavior.

## 9. Future opportunities

Potential future improvements include:
- Authenticated user accounts and cross-session access.
- More comprehensive security, accessibility, and performance testing.
- Expanded resume and job-description evaluation.
- Additional AI provider support.
- Further improvements to persistent data management.

These are future opportunities, not capabilities claimed as completed.

## 10. Conclusion

CareerPilot AI demonstrates how generative AI, deterministic analysis, and structured workflows can be combined to create a practical career development assistant.

Building the project provided hands-on experience in AI integration, Python application development, data persistence, error handling, automated testing, and end-to-end product validation.

**Built by Mohammad Kattubadi | VibeForge 2026**
