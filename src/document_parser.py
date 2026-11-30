"""Document Parser module for PDF and DOCX resume extraction and validation."""
import io
import re
import zipfile
from pathlib import Path
from typing import Dict, Optional, Tuple

import pymupdf
import docx


MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB compressed upload limit
MAX_DECOMPRESSED_DOCX_BYTES = 25 * 1024 * 1024
MAX_DECOMPRESSION_RATIO = 50.0
MAX_DOCX_ENTRIES = 2000
MAX_PDF_PAGES = 200
MAX_EXTRACTED_TEXT_CHARS = 1_000_000
PDF_MAGIC_BYTES = b"%PDF-"


class DocumentValidationError(Exception):
    """Raised when document fails validation checks."""


class DocumentParser:
    """Handles extracting, cleaning, and validating text from PDF and DOCX files."""

    @staticmethod
    def validate_file(file_bytes: bytes, filename: str) -> str:
        """Validate upload size, extension, and file signature."""
        if not file_bytes:
            raise DocumentValidationError("The uploaded file is empty (0 bytes). Please upload a valid document.")
        if len(file_bytes) > MAX_FILE_SIZE_BYTES:
            raise DocumentValidationError("File size exceeds maximum allowed limit (10MB).")

        clean_filename = Path(str(filename or "")).name.replace("\x00", "")
        ext = Path(clean_filename).suffix.lower().lstrip(".")
        if not ext:
            raise DocumentValidationError("The file has no extension. Please upload a .pdf or .docx file.")
        if ext not in {"pdf", "docx"}:
            raise DocumentValidationError(f"Unsupported file format: .{ext}. Only PDF (.pdf) and Word (.docx) are supported.")

        if ext == "pdf" and PDF_MAGIC_BYTES not in file_bytes[:1024]:
            raise DocumentValidationError("Invalid PDF: File does not contain standard PDF header signature (%PDF-).")
        if ext == "docx" and not file_bytes.startswith(b"PK"):
            raise DocumentValidationError("Invalid DOCX: File does not contain standard ZIP/DOCX header signature (PK).")
        return ext

    @staticmethod
    def parse_pdf(file_bytes: bytes) -> str:
        """Extract bounded text from a PDF; never expose parser internals to the UI."""
        doc = None
        try:
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            if doc.page_count == 0:
                raise DocumentValidationError("The PDF file contains 0 pages.")
            if doc.page_count > MAX_PDF_PAGES:
                raise DocumentValidationError(f"PDF exceeds the maximum supported page count ({MAX_PDF_PAGES}).")

            extracted_text = []
            total_chars = 0
            for page_num in range(doc.page_count):
                page_text = doc.load_page(page_num).get_text("text")
                if page_text:
                    total_chars += len(page_text)
                    if total_chars > MAX_EXTRACTED_TEXT_CHARS:
                        raise DocumentValidationError("Extracted document text exceeds the maximum supported size.")
                    extracted_text.append(page_text)

            full_text = "\n".join(extracted_text).strip()
            if not full_text:
                raise DocumentValidationError("Could not extract readable text from this PDF. It may be scanned or image-based.")
            return DocumentParser.clean_text(full_text)
        except DocumentValidationError:
            raise
        except Exception:
            raise DocumentValidationError("Failed to parse PDF. The file may be damaged or unsupported.") from None
        finally:
            if doc is not None:
                doc.close()

    @staticmethod
    def parse_docx(file_bytes: bytes) -> str:
        """Extract text from DOCX with archive, expansion, and output bounds."""
        try:
            file_stream = io.BytesIO(file_bytes)
            with zipfile.ZipFile(file_stream, "r") as zf:
                entries = zf.infolist()
                if len(entries) > MAX_DOCX_ENTRIES:
                    raise DocumentValidationError(f"DOCX contains too many archive entries (limit: {MAX_DOCX_ENTRIES}).")
                if any(info.flag_bits & 0x1 for info in entries):
                    raise DocumentValidationError("Encrypted DOCX files are not supported.")

                total_uncompressed = sum(info.file_size for info in entries)
                if total_uncompressed > MAX_DECOMPRESSED_DOCX_BYTES:
                    raise DocumentValidationError("DOCX uncompressed content exceeds the safety limit (25MB).")

                compressed_size = max(len(file_bytes), 1)
                if (total_uncompressed / compressed_size) > MAX_DECOMPRESSION_RATIO and total_uncompressed > 5 * 1024 * 1024:
                    raise DocumentValidationError("DOCX compression ratio indicates a potential zip bomb.")

                names = {info.filename for info in entries}
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise DocumentValidationError("Archive does not contain required Word document structures.")

            file_stream.seek(0)
            document = docx.Document(file_stream)
            paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    row_texts = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if row_texts:
                        paragraphs.append(" | ".join(row_texts))

            full_text = "\n".join(paragraphs).strip()
            if not full_text:
                raise DocumentValidationError("Could not extract any readable text from DOCX file.")
            if len(full_text) > MAX_EXTRACTED_TEXT_CHARS:
                raise DocumentValidationError("Extracted document text exceeds the maximum supported size.")
            return DocumentParser.clean_text(full_text)
        except DocumentValidationError:
            raise
        except (zipfile.BadZipFile, KeyError, ValueError, OSError, docx.opc.exceptions.PackageNotFoundError):
            raise DocumentValidationError("Failed to parse DOCX. The file may be damaged or unsupported.") from None
        except Exception:
            raise DocumentValidationError("Failed to parse DOCX. The file may be damaged or unsupported.") from None

    @classmethod
    def extract_text(cls, file_bytes: bytes, filename: str) -> Tuple[str, str]:
        """Validate and extract text from uploaded file. Returns (clean_text, file_type)."""
        file_type = cls.validate_file(file_bytes, filename)
        text = cls.parse_pdf(file_bytes) if file_type == "pdf" else cls.parse_docx(file_bytes)
        return text, file_type

    @staticmethod
    def clean_text(text: str) -> str:
        """Normalize line breaks and excessive whitespace while preserving structure."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.replace("\u00a0", " ").replace("\t", " ")
        cleaned_lines = [re.sub(r"[ ]{2,}", " ", line).strip() for line in text.split("\n")]
        return "\n".join(cleaned_lines).strip()

    @staticmethod
    def quick_contact_extraction(text: str) -> Dict[str, Optional[str]]:
        """Extract email, phone, and plausible candidate name using regex heuristics."""
        email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
        email = email_match.group(0) if email_match else None
        phone_match = re.search(r"(\+?\d{1,3}[-.\s]?)?(\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}", text)
        phone = phone_match.group(0).strip() if phone_match else None
        name = None
        for line in text.split("\n")[:5]:
            line = line.strip()
            if line and len(line) <= 50 and not any(k in line.lower() for k in ["resume", "curriculum", "vitae", "summary", "profile", "contact", "@", "http", "phone"]):
                if re.match(r"^[A-Z][A-Za-z\s.'-]{2,40}$", line):
                    name = line
                    break
        return {"name": name or "Candidate", "email": email, "phone": phone}
