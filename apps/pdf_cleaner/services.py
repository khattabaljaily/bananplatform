import io
import re

import fitz
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

from apps.ocr_tools.services import extract_text_from_document


def _extract_pdf_text_by_page(pdf_bytes: bytes) -> list[str]:
    doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    pages_text = []
    for page in doc:
        text = page.get_text('text').strip()
        pages_text.append(text)
    return pages_text


def _contains_arabic(text: str) -> bool:
    return bool(re.search(r'[\u0600-\u06FF]', text or ''))


def _normalize_page_text(page_text: str) -> str:
    if not page_text:
        return ''
    lines = []
    previous = ''
    for raw_line in page_text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = re.sub(r'\s+', ' ', raw_line).strip()
        if not line:
            if previous:
                lines.append(previous)
                previous = ''
            continue

        if previous:
            if previous.endswith('-') and not _contains_arabic(previous):
                previous = previous[:-1] + line
            else:
                previous = f'{previous} {line}'
        else:
            previous = line

    if previous:
        lines.append(previous)
    return '\n'.join(lines).strip()


def _build_clean_docx(pages_text: list[str]) -> bytes:
    document = Document()
    has_any_text = False

    for idx, page_text in enumerate(pages_text, start=1):
        if not page_text:
            continue

        has_any_text = True
        document.add_heading(f'Page {idx}', level=2)
        normalized_page = _normalize_page_text(page_text)
        for line in normalized_page.splitlines():
            normalized = line.strip()
            if not normalized:
                continue
            paragraph = document.add_paragraph(normalized)
            if _contains_arabic(normalized):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    if not has_any_text:
        raise ValueError('No readable text was found inside the PDF.')

    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def clean_pdf_to_docx(pdf_bytes: bytes) -> dict:
    try:
        pages_text = _extract_pdf_text_by_page(pdf_bytes)
        combined_text = '\n'.join(pages_text).strip()
        if not combined_text:
            fallback = extract_text_from_document('scanned.pdf', pdf_bytes, language_hint='auto')
            if not fallback.get('ok'):
                return {'ok': False, 'error': fallback.get('error', 'No readable text was found inside the PDF.')}

            fallback_text = fallback.get('text', '').strip()
            if not fallback_text:
                return {'ok': False, 'error': 'No readable text was found inside the PDF.'}

            pages_text = fallback_text.split('\n\n')
            combined_text = fallback_text

        output_docx = _build_clean_docx(pages_text)
        return {
            'ok': True,
            'docx_bytes': output_docx,
            'extracted_chars': len(combined_text),
        }
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}
