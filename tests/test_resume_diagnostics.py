from types import SimpleNamespace

from src.resume_diagnostics import build_resume_consistency_report


def test_resume_consistency_report_matches_dashboard_and_history():
    database = SimpleNamespace(db_path="/tmp/guest-session/careerpilot_guest.db")
    report = build_resume_consistency_report(
        {"resumes_count": 1},
        [{"id": 7, "candidate_name": "Alex Morgan", "filename": "sample_resume.pdf"}],
        "12345678-abcd",
        database,
    )

    assert report["counts_match"] is True
    assert report["dashboard_count"] == 1
    assert report["history_count"] == 1
    assert report["resume_rows"] == [
        {"id": 7, "candidate_name": "Alex Morgan", "filename": "sample_resume.pdf"}
    ]
    assert report["storage_backend"] == "SimpleNamespace"
    assert report["storage_location"] == "careerpilot_guest.db"
    assert report["visitor_id_masked"] == "…abcd"


def test_resume_consistency_report_flags_count_mismatch_without_mutation():
    database = SimpleNamespace(db_path="/tmp/careerpilot.db")
    resumes = []
    report = build_resume_consistency_report(
        {"resumes_count": 1}, resumes, "visitor-1234", database
    )

    assert report["counts_match"] is False
    assert report["dashboard_count"] == 1
    assert report["history_count"] == 0
    assert resumes == []
