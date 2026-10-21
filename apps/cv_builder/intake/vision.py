"""
AI reading of photos and scanned documents with DeepSeek (vision), through the platform's single LLM client.

Why: Tesseract is unusable for Arabic (even on clean images it returns scrambled, reversed text) and for
phone photos. DeepSeek reads the image directly and returns the same structured JSON as the text path, in one call.

Privacy: passports/ID cards are screened locally *before* anything is sent (see views.intake) and the prompt also
tells the model not to read them. Nothing here writes to disk.
"""
import io
import logging

from django.conf import settings

from apps.credits import llm

from .. import services

logger = logging.getLogger(__name__)

MAX_PAGES = 4            # pages of a scanned PDF we read (one price per file)
MAX_EDGE = 1300          # longest image side sent to the model (DeepSeek resizes to ~1300 anyway)
JPEG_QUALITY = 85
MAX_OUTPUT_TOKENS = 8000


def is_enabled() -> bool:
    return bool(getattr(settings, 'DEEPSEEK_API_KEY', ''))


def _normalise(img) -> bytes:
    """Upright, RGB, downscaled JPEG bytes."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(img).convert('RGB')
    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=JPEG_QUALITY, optimize=True)
    return buf.getvalue()


def prepare_images(name: str, data: bytes) -> list[bytes]:
    """JPEG bytes for each page/image to read. Raises ValueError when the file cannot be opened."""
    from pathlib import Path
    from PIL import Image
    ext = Path(name).suffix.lower()
    try:
        if ext == '.pdf':
            import fitz
            doc = fitz.open(stream=data, filetype='pdf')
            pages = []
            for i in range(min(len(doc), MAX_PAGES)):
                pix = doc[i].get_pixmap(matrix=fitz.Matrix(2, 2))
                pages.append(_normalise(Image.frombytes('RGB', (pix.width, pix.height), pix.samples)))
            if not pages:
                raise ValueError('empty pdf')
            return pages
        return [_normalise(Image.open(io.BytesIO(data)))]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f'unreadable file: {exc}') from exc


def read_document(images: list[bytes], filename: str) -> dict:
    """
    One call that classifies and extracts. Returns {'ok', 'doc_type', 'data', 'error'}.
    doc_type == 'passport' means the model refused to read an identity document (data is empty).
    """
    res = llm.chat(
        services.extraction_system_prompt('image'),
        f'FILE NAME: {filename}\nRead the document in the image(s) above and return the JSON.',
        temperature=0.1, max_tokens=MAX_OUTPUT_TOKENS, timeout=90, images=images,
        service_key='intake_vision',     # a scanned PDF is first charged as intake_doc; limits must still be the vision ones
    )

    def fail(msg):
        return {'ok': False, 'doc_type': 'other', 'data': {}, 'error': msg}

    if not res['ok']:
        err = res['error'] or ''
        if 'not configured' in err:
            return fail('AI reading is not available right now.')
        if 'timed out' in err:
            return fail('The AI service timed out. Please try again.')
        if err.startswith('API error: 400'):
            return fail('This image could not be processed. Try a clearer photo or a PDF.')
        if err.startswith('API error: 429'):
            return fail('The AI service is busy. Please try again in a minute.')
        return fail('The AI service had a problem. Please try again.')
    if res['finish'] == 'length':
        return fail('This document is too long to read in one go. Upload fewer pages.')
    try:
        doc_type, data = services.parse_extraction(res['content'])
    except Exception as exc:
        logger.error('Vision JSON decode error: %s', exc)
        return fail('Could not understand the AI response. Please try again.')
    return {'ok': True, 'doc_type': doc_type, 'data': data, 'error': None}
