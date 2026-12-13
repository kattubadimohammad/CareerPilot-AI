"""Helpers for restoring an owned saved resume into the active Streamlit session."""


def load_saved_resume(database, visitor_id: str, resume_id: int, session_state) -> dict | None:
    """Load a resume only when it belongs to visitor_id; perform no database writes."""
    record = database.get_resume(visitor_id, resume_id)
    if record is None:
        return None

    parsed_data = record.get("parsed_data")
    raw_text = record.get("raw_text")
    if not isinstance(parsed_data, dict) or not isinstance(raw_text, str):
        raise ValueError("Saved resume content is incomplete.")

    session_state["active_resume_data"] = parsed_data
    session_state["active_resume_text"] = raw_text
    session_state["active_resume_id"] = resume_id
    session_state["active_resume_is_demo"] = False
    # A restored record is already analyzed; do not force a re-analysis on rerun.
    session_state["last_analyzed_file_sig"] = None
    return {"id": resume_id, "filename": record.get("filename", "Resume")}
