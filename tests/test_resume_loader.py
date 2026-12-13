"""Tests for restoring saved resumes into the active session."""
import pytest

from src.resume_loader import load_saved_resume


class FakeDatabase:
    def __init__(self, record):
        self.record = record
        self.calls = []

    def get_resume(self, visitor_id, resume_id):
        self.calls.append((visitor_id, resume_id))
        return self.record


def test_load_saved_resume_restores_parsed_content_without_writes():
    record = {
        "filename": "sample_resume.pdf",
        "raw_text": "ALEX MORGAN",
        "parsed_data": {"candidate_name": "Alex Morgan", "skills": ["Python"]},
    }
    db = FakeDatabase(record)
    state = {}
    result = load_saved_resume(db, "visitor-a", 6, state)

    assert result == {"id": 6, "filename": "sample_resume.pdf"}
    assert state["active_resume_data"] == record["parsed_data"]
    assert state["active_resume_text"] == "ALEX MORGAN"
    assert state["active_resume_id"] == 6
    assert state["active_resume_is_demo"] is False
    assert state["last_analyzed_file_sig"] is None
    assert db.calls == [("visitor-a", 6)]


def test_load_saved_resume_does_not_load_missing_or_foreign_record():
    db = FakeDatabase(None)
    state = {"active_resume_id": None}
    assert load_saved_resume(db, "visitor-a", 6, state) is None
    assert state == {"active_resume_id": None}
    assert db.calls == [("visitor-a", 6)]


def test_load_saved_resume_rejects_incomplete_record():
    db = FakeDatabase({"filename": "broken.pdf", "raw_text": None, "parsed_data": {}})
    with pytest.raises(ValueError, match="incomplete"):
        load_saved_resume(db, "visitor-a", 6, {})
