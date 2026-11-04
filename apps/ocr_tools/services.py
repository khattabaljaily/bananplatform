import io
import logging
import re
from pathlib import Path

import fitz
from django.conf import settings
from PIL import Image, ImageFilter, ImageOps

logger = logging.getLogger(__name__)

VISION_PAGES_PER_CALL = 4
VISION_MAX_PAGES = 12            # = limits.LIMITS['ocr_extract'].calls × images


_OCR_SETUP_ERROR = (
    'OCR backend is not available on this server. '
    'Install pytesseract and system package "tesseract-ocr" '
    '(and "tesseract-ocr-ara" for Arabic).'
)


def _resolve_tesseract_lang(language_hint: str) -> str:
    if language_hint == 'ar':
        return 'ara'
    if language_hint == 'en':
        return 'eng'
    return 'ara+eng'


def _contains_arabic(text: str) -> bool:
    return bool(re.search(r'[\u0600-\u06FF]', text or ''))


def _normalize_text(text: str) -> str:
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _preprocess_for_ocr(image: Image.Image) -> Image.Image:
    gray = image.convert('L')
    gray = ImageOps.autocontrast(gray)
    gray = gray.filter(ImageFilter.MedianFilter(size=3))
    gray = gray.filter(ImageFilter.SHARPEN)
    bw = gray.point(lambda x: 255 if x > 150 else 0, mode='1').convert('L')
    return bw


def _score_candidate(text: str, expected_lang: str) -> tuple:
    normalized = _normalize_text(text)
    if not normalized:
        return (0, 0, 0)
    length_score = len(normalized)
    words_score = len(normalized.split())
    arabic_bonus = 0
    if expected_lang == 'ar':
        arabic_bonus = 1000 if _contains_arabic(normalized) else 0
    return (arabic_bonus, words_score, length_score)


def _run_tesseract_multi_pass(image: Image.Image, language_hint: str) -> str:
    try:
        import pytesseract
    except Exception:
        raise RuntimeError(_OCR_SETUP_ERROR)

    lang = _resolve_tesseract_lang(language_hint)
    prepared = _preprocess_for_ocr(image)
    candidates = []

    for base_image in (image, prepared):
        for psm in (6, 11):
            config = f'--oem 3 --psm {psm}'
            try:
                text = pytesseract.image_to_string(base_image, lang=lang, config=config)
            except Exception as exc:
                if 'Failed loading language' in str(exc) or 'Error opening data file' in str(exc):
                    raise RuntimeError(
                        'Arabic/English OCR language data is missing. '
                        'Install "tesseract-ocr-ara" and "tesseract-ocr-eng" on the server.'
                    )
                continue
            candidates.append((text, _score_candidate(text, language_hint)))

    if not candidates:
        return ''

    candidates.sort(key=lambda item: item[1], reverse=True)
    return _normalize_text(candidates[0][0])


def _ocr_image_with_tesseract(image_bytes: bytes, language_hint: str) -> str:
    image = Image.open(io.BytesIO(image_bytes)).convert('RGB')
    return _run_tesseract_multi_pass(image, language_hint)


def _extract_text_from_pdf(file_bytes: bytes) -> str:
    """Text layer of a PDF, rebuilt into paragraphs (see apps.core.textdoc)."""
    from apps.core import textdoc
    return textdoc.extract_pdf(io.BytesIO(file_bytes)).strip()


def _ocr_scanned_pdf_with_tesseract(file_bytes: bytes, language_hint: str) -> str:
    doc = fitz.open(stream=file_bytes, filetype='pdf')
    page_texts = []

    for page in doc:
        pix = page.get_pixmap(matrix=fitz.Matrix(2.6, 2.6), alpha=False)
        image = Image.open(io.BytesIO(pix.tobytes('png'))).convert('RGB')
        txt = _run_tesseract_multi_pass(image, language_hint)
        if txt:
            page_texts.append(txt)

    return _normalize_text('\n\n'.join(page_texts))


_VISION_PROMPT = (
    "You are an OCR engine. Transcribe ALL the text visible in the image(s) exactly as written: keep the original language "
    "and script (Arabic stays Arabic), the reading order, paragraphs and line breaks. Do not translate, summarise, "
    "correct, explain or add anything.\n"
    "Mark the structure with this light markup and nothing else: '# ' before a title, '## ' before a section heading, "
    "'- ' before a bullet item, '1. ' style numbers before numbered items, and tables as one line per row written "
    "'| cell | cell |'. Separate paragraphs with a blank line. "
    "If several images are given they are consecutive pages: separate pages with a blank line. "
    "Return ONLY the transcribed text. If there is no readable text return an empty answer."
)


def _ocr_with_vision(images: list[bytes]) -> str:
    """AI transcription (DeepSeek vision) of page images, in batches. Returns '' when unavailable or nothing was read."""
    if not getattr(settings, 'DEEPSEEK_API_KEY', ''):
        return ''
    from apps.credits import llm
    parts = []
    for i in range(0, min(len(images), VISION_MAX_PAGES), VISION_PAGES_PER_CALL):
        res = llm.chat(_VISION_PROMPT, 'Transcribe the text in the image(s) above.', temperature=0.0, max_tokens=8000,
                       timeout=90, images=images[i:i + VISION_PAGES_PER_CALL], service_key='cv_ocr')
        if not res['ok']:
            logger.warning('Vision OCR failed (%s); falling back to local OCR', res.get('code'))
            return ''
        if res['content'].strip():
            parts.append(res['content'].strip())
    return _normalize_text('\n\n'.join(parts))


def _page_images_for_vision(file_name: str, file_bytes: bytes) -> list[bytes]:
    from apps.cv_builder.intake.vision import prepare_images
    return prepare_images(file_name, file_bytes, max_pages=VISION_MAX_PAGES)


def _try_vision(file_name: str, file_bytes: bytes) -> str:
    try:
        return _ocr_with_vision(_page_images_for_vision(file_name, file_bytes))
    except Exception:
        logger.exception('Vision OCR error; falling back to local OCR')
        return ''


def extract_text_from_document(file_name: str, file_bytes: bytes, language_hint: str = 'auto') -> dict:
    """Claude Opus reads every page (also of a PDF with text: the best result), through enjaz-docai, charged under the
    job's service; local OCR only if the AI cannot. Returns {'ok', 'text'} or {'ok': False, 'error'}."""
    from enjaz_docai import ocr as docai_ocr
    from apps.credits import docai_bridge
    if Path(file_name).suffix.lower() == '.pdf':
        file_bytes = docai_bridge.first_pages(file_bytes)
    if docai_bridge.api_enabled():
        result = docai_bridge.api_run('ocr_text', raw=file_bytes, name=file_name)
        return {'ok': True, 'text': result['job']['text']} if result['ok'] else {'ok': False, 'error': result['error']}
    result = docai_ocr.extract_text(docai_bridge.chat, file_name, file_bytes, language_hint, prefer_ai=True)
    return {'ok': True, 'text': result['text']} if result.get('ok') else {'ok': False, 'error': result.get('error') or ''}


def extract_text_locally(file_name: str, file_bytes: bytes, language_hint: str = 'auto') -> dict:
    """The former engine (DeepSeek vision, then Tesseract), kept for the callers outside the OCR service."""
    suffix = Path(file_name).suffix.lower()

    try:
        if suffix == '.pdf':
            text = _extract_text_from_pdf(file_bytes)
            if not text:                                   # scanned PDF: AI transcription first, Tesseract as the fallback
                text = _try_vision(file_name, file_bytes) or _ocr_scanned_pdf_with_tesseract(file_bytes, language_hint)
        elif suffix in {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}:
            text = _try_vision(file_name, file_bytes) or _ocr_image_with_tesseract(file_bytes, language_hint)
        else:
            return {'ok': False, 'error': 'Unsupported file format. Use PDF or image files.'}

        text = _normalize_text(text)
        if not text:
            return {'ok': False, 'error': 'No readable text was detected in the uploaded file.'}

        return {'ok': True, 'text': text}
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}
