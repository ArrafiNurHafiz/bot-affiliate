"""Document text extraction for PDF and DOCX files."""

from pathlib import Path
import re

import docx
import pypdf

_URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+")


class DocumentExtractionError(Exception):
    """Raised when document text extraction fails."""


def _extract_pdf(path: Path) -> str:
    """Extract text from all pages of a PDF file."""
    try:
        reader = pypdf.PdfReader(str(path))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to open PDF '{path}': {exc}") from exc

    if getattr(reader, "is_encrypted", False):
        raise DocumentExtractionError(f"PDF '{path}' is encrypted")

    try:
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to read PDF '{path}': {exc}") from exc

    return "\n\n".join(part.strip() for part in pages if part.strip())


def _extract_docx(path: Path) -> str:
    """Extract text from paragraphs of a DOCX file."""
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to open DOCX '{path}': {exc}") from exc

    paragraphs = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    return "\n\n".join(paragraphs)


def extract_document_text(file_path: str, max_chars: int = 12000) -> str:
    """Extract and cleanly truncate text from a `.pdf` or `.docx` file."""
    path = Path(file_path)
    if not path.is_file():
        raise DocumentExtractionError(f"File not found: '{file_path}'")

    ext = path.suffix.lower()
    if ext == ".pdf":
        text = _extract_pdf(path)
    elif ext == ".docx":
        text = _extract_docx(path)
    else:
        raise DocumentExtractionError(f"Unsupported document extension: '{ext}'")

    cleaned = text.strip()
    if not cleaned:
        raise DocumentExtractionError(f"No extractable text found in '{file_path}'")

    if max_chars <= 0:
        raise DocumentExtractionError("max_chars must be a positive integer")

    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip()

    return cleaned


def extract_document_urls(file_path: str) -> list[str]:
    """Extract unique HTTP(S) URLs from text and embedded hyperlinks in a PDF or DOCX."""
    path = Path(file_path)
    if not path.is_file():
        return []

    urls: list[str] = []
    seen: set[str] = set()

    def _add(raw_url: str) -> None:
        cleaned = raw_url.rstrip(".,;:!?")
        if cleaned.startswith(("http://", "https://")) and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)

    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            reader = pypdf.PdfReader(str(path))
            for page in reader.pages:
                for match in _URL_RE.findall(page.extract_text() or ""):
                    _add(match)
                annots = page.get("/Annots") or []
                for annot in annots:
                    obj = annot.get_object()
                    action = obj.get("/A") or {}
                    uri = action.get("/URI")
                    if isinstance(uri, str):
                        _add(uri)
        elif ext == ".docx":
            document = docx.Document(str(path))
            for p in document.paragraphs:
                for match in _URL_RE.findall(p.text or ""):
                    _add(match)
            for rel in document.part.rels.values():
                if getattr(rel, "reltype", "").endswith("/hyperlink") and getattr(rel, "target_ref", ""):
                    _add(str(rel.target_ref))
    except Exception:
        return urls

    return urls
