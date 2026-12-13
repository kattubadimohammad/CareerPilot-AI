"""Read-only diagnostics for dashboard resume-count consistency."""
from pathlib import Path
from typing import Any


def build_resume_consistency_report(
    stats: dict[str, Any],
    resumes: list[dict[str, Any]],
    visitor_id: str,
    database: object,
) -> dict[str, Any]:
    """Compare the dashboard aggregate with the resume rows loaded for one render."""
    dashboard_count = int(stats.get("resumes_count", 0))
    history_count = len(resumes)
    db_path = getattr(database, "db_path", None)
    storage_name = Path(db_path).name if db_path else "managed/remote storage"
    visitor_text = str(visitor_id or "")
    masked_visitor = f"…{visitor_text[-4:]}" if len(visitor_text) > 4 else "unavailable"

    return {
        "dashboard_count": dashboard_count,
        "history_count": history_count,
        "counts_match": dashboard_count == history_count,
        "resume_rows": [
            {
                "id": row.get("id"),
                "candidate_name": row.get("candidate_name") or "Unknown",
                "filename": row.get("filename") or "Unknown",
            }
            for row in resumes
        ],
        "storage_backend": type(database).__name__,
        "storage_location": storage_name,
        "visitor_id_masked": masked_visitor,
    }
