"""Read text out of uploaded files (PDF, DOCX, images via OCR) for the intake pipeline."""
import io
from pathlib import Path

ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.png', '.jpg', '.jpeg', '.webp'}
MAX_BYTES = 10 * 1024 * 1024  # 10 MB per file
MAX_TEXT_CHARS = 20000


def validate_upload(name: str, size: int) -> str | None:
    """Return an error message, or None if the file is acceptable."""
    ext = Path(name or '').suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return 'Unsupported file type. Use PDF, Word (.docx) or an image (PNG/JPG).'
    if size > MAX_BYTES:
        return 'File is too large (maximum 10 MB).'
    if size == 0:
        return 'The file is empty.'
    return None


def _docx_text(data: bytes) -> str:
    import docx
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(' | '.join(cell.text.strip() for cell in row.cells))
    return '\n'.join(parts)


def extract_text(name: str, data: bytes, language_hint: str = 'auto') -> dict:
    """
    Returns {'ok': True, 'text': str} or {'ok': False, 'error': str}.
    Scanned PDFs and images go through OCR (apps.ocr_tools, Tesseract ara+eng).
    """
    ext = Path(name).suffix.lower()
    try:
        if ext == '.docx':
            text = _docx_text(data)
        else:
            from apps.ocr_tools.services import extract_text_from_document
            res = extract_text_from_document(name, data, language_hint)
            if not res['ok']:
                return {'ok': False, 'error': res['error']}
            text = res['text']
    except Exception:
        return {'ok': False, 'error': 'Could not read this file. Make sure it is not corrupted or password-protected.'}
    text = (text or '').strip()
    if not text:
        return {'ok': False, 'error': 'No readable text was found in this file.'}
    return {'ok': True, 'text': text[:MAX_TEXT_CHARS]}
