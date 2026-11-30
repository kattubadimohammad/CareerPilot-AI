"""Tests for bounded and defensive document parsing."""
import io
import zipfile

import docx
import pytest
import pymupdf

from src.document_parser import (
    DocumentParser,
    DocumentValidationError,
    MAX_DOCX_ENTRIES,
    MAX_PDF_PAGES,
)


def create_sample_pdf(text: str, pages: int = 1) -> bytes:
    document = pymupdf.open()
    for _ in range(pages):
        page = document.new_page()
        page.insert_text((50, 50), text)
    content = document.tobytes()
    document.close()
    return content


def create_sample_docx(text: str) -> bytes:
    document = docx.Document()
    for line in text.split("\n"):
        if line.strip():
            document.add_paragraph(line)
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def test_pdf_parsing():
    content = "Alice Johnson\nalice@example.com\nPython, Django, PostgreSQL"
    extracted, file_type = DocumentParser.extract_text(create_sample_pdf(content), "resume.pdf")
    assert file_type == "pdf"
    assert "Alice Johnson" in extracted
    assert "alice@example.com" in extracted
    assert "Python" in extracted


def test_docx_parsing():
    content = "Bob Smith\nbob@example.org\nDocker, Kubernetes, AWS"
    extracted, file_type = DocumentParser.extract_text(create_sample_docx(content), "resume.docx")
    assert file_type == "docx"
    assert "Bob Smith" in extracted
    assert "bob@example.org" in extracted
    assert "Kubernetes" in extracted


def test_validation_errors():
    with pytest.raises(DocumentValidationError, match="empty"):
        DocumentParser.validate_file(b"", "empty.pdf")
    with pytest.raises(DocumentValidationError, match="Unsupported file format"):
        DocumentParser.validate_file(b"%PDF-1.4 content", "resume.txt")
    with pytest.raises(DocumentValidationError, match="exceeds maximum"):
        DocumentParser.validate_file(b"%PDF-" + (b"x" * (11 * 1024 * 1024)), "large.pdf")


def test_magic_byte_validation():
    with pytest.raises(DocumentValidationError, match="standard PDF header signature"):
        DocumentParser.validate_file(b"MZExecutableFileContent", "malicious.pdf")
    with pytest.raises(DocumentValidationError, match="standard ZIP/DOCX header signature"):
        DocumentParser.validate_file(b"TextContentNotZip", "malicious.docx")
    assert DocumentParser.validate_file(b"\xef\xbb\xbf%PDF-1.5 test", "mobile.pdf") == "pdf"
    assert DocumentParser.validate_file(b"%PDF-1.4", "resume.PDF") == "pdf"
    assert DocumentParser.validate_file(b"PK\x03\x04", "resume.DOCX") == "docx"
    with pytest.raises(DocumentValidationError, match="no extension"):
        DocumentParser.validate_file(b"%PDF-1.4", "resume_without_extension")


def test_docx_requires_both_openxml_core_parts():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(DocumentValidationError, match="required Word document structures"):
        DocumentParser.parse_docx(stream.getvalue())


def test_docx_archive_entry_count_is_bounded():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for index in range(MAX_DOCX_ENTRIES + 1):
            archive.writestr(f"extra/{index}.txt", "x")
    with pytest.raises(DocumentValidationError, match="too many archive entries"):
        DocumentParser.parse_docx(stream.getvalue())


def test_pdf_page_count_is_bounded():
    pdf_bytes = create_sample_pdf("page", pages=MAX_PDF_PAGES + 1)
    with pytest.raises(DocumentValidationError, match="maximum supported page count"):
        DocumentParser.parse_pdf(pdf_bytes)


def test_corrupt_files_return_generic_errors_without_parser_details():
    with pytest.raises(DocumentValidationError, match="damaged or unsupported") as error:
        DocumentParser.parse_docx(b"PK\\x03\\x04not-a-real-zip")
    assert "Traceback" not in str(error.value)
    with pytest.raises(DocumentValidationError, match="damaged or unsupported"):
        DocumentParser.parse_pdf(b"%PDF-1.7 not a real PDF")


def test_quick_contact_extraction():
    text = "Charlie Brown\nSoftware Engineer\ncharlie@peanuts.com\n(555) 123-4567\nSummary..."
    contact = DocumentParser.quick_contact_extraction(text)
    assert contact["name"] == "Charlie Brown"
    assert contact["email"] == "charlie@peanuts.com"
    assert "123-4567" in contact["phone"]


def test_pymupdf_supported_import_no_deprecation_warning():
    import importlib
    import warnings
    import src.document_parser as dp_module
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        importlib.reload(dp_module)
        pdf_bytes = create_sample_pdf("Verification PDF for PyMuPDF import.")
        text, file_type = dp_module.DocumentParser.extract_text(pdf_bytes, "verify.pdf")
    assert file_type == "pdf"
    assert "Verification PDF" in text
    assert hasattr(dp_module, "pymupdf")
    assert not hasattr(dp_module, "fitz")
    assert not [warning for warning in caught if "fitz" in str(warning.message).lower()]
