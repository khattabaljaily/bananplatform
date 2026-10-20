"""
AI reading of photos and scanned documents with Claude (vision), through the official `anthropic` SDK.

Why: Tesseract is unusable for Arabic (even on clean images it returns scrambled, reversed text) and for
phone photos. Claude reads the image directly and returns the same structured JSON as the text path, in one call.

Privacy: passports/ID cards are screened locally *before* anything is sent (see views.intake) and the prompt also
tells the model not to read them. Nothing here writes to disk.
"""
import base64
import io
import logging

from django.conf import settings

from apps.credits.usage import record_usage

from .. import services

logger = logging.getLogger(__name__)

MAX_PAGES = 4            # pages of a scanned PDF we read (one price per file)
MAX_EDGE = 1568          # longest image side sent to the model (larger is downscaled by the API anyway)
JPEG_QUALITY = 85
MAX_OUTPUT_TOKENS = 8000


def is_enabled() -> bool:
    return bool(getattr(settings, 'ANTHROPIC_API_KEY', ''))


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
    import anthropic
    model = settings.VISION_MODEL
    content = [
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                     'data': base64.standard_b64encode(img).decode('ascii')}}
        for img in images
    ]
    content.append({'type': 'text', 'text': f'FILE NAME: {filename}\nRead the document in the image(s) above and return the JSON.'})

    def fail(msg, log=None):
        if log:
            logger.error(log)
        record_usage(model, None, success=False)
        return {'ok': False, 'doc_type': 'other', 'data': {}, 'error': msg}

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, max_retries=2, timeout=90.0)
    try:
        resp = client.messages.create(
            model=model, max_tokens=MAX_OUTPUT_TOKENS,
            system=services.extraction_system_prompt('image'),
            output_config={'effort': 'low'},
            messages=[{'role': 'user', 'content': content}],
        )
    except anthropic.AuthenticationError:
        return fail('AI reading is not available right now.', 'Anthropic authentication failed (check ANTHROPIC_API_KEY)')
    except anthropic.PermissionDeniedError:
        return fail('AI reading is not available right now.', 'Anthropic permission denied for the vision model')
    except anthropic.BadRequestError as exc:
        return fail('This image could not be processed. Try a clearer photo or a PDF.', f'Anthropic bad request: {exc.message}')
    except anthropic.RateLimitError:
        return fail('The AI service is busy. Please try again in a minute.', 'Anthropic rate limited')
    except anthropic.APITimeoutError:
        return fail('The AI service timed out. Please try again.')
    except anthropic.APIConnectionError:
        return fail('Could not reach the AI service. Please try again.')
    except anthropic.APIStatusError as exc:
        return fail('The AI service had a problem. Please try again.', f'Anthropic API error {exc.status_code}')

    usage = resp.usage
    record_usage(model, {
        'prompt_tokens': (usage.input_tokens or 0) + (getattr(usage, 'cache_creation_input_tokens', 0) or 0)
                         + (getattr(usage, 'cache_read_input_tokens', 0) or 0),
        'prompt_cache_hit_tokens': getattr(usage, 'cache_read_input_tokens', 0) or 0,
        'completion_tokens': usage.output_tokens or 0,
    }, success=True)

    if resp.stop_reason == 'refusal':
        return {'ok': False, 'doc_type': 'other', 'data': {}, 'error': 'The AI service could not read this document.'}
    if resp.stop_reason == 'max_tokens':
        return {'ok': False, 'doc_type': 'other', 'data': {}, 'error': 'This document is too long to read in one go. Upload fewer pages.'}
    text = ''.join(b.text for b in resp.content if b.type == 'text')
    try:
        doc_type, data = services.parse_extraction(text)
    except Exception as exc:
        logger.error('Vision JSON decode error: %s', exc)
        return {'ok': False, 'doc_type': 'other', 'data': {}, 'error': 'Could not understand the AI response. Please try again.'}
    return {'ok': True, 'doc_type': doc_type, 'data': data, 'error': None}
