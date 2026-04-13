import io
import re
from pathlib import Path

import fitz
from PIL import Image, ImageFilter, ImageOps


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
    doc = fitz.open(stream=file_bytes, filetype='pdf')
    pages = []
    for page in doc:
        txt = page.get_text('text').strip()
        if txt:
            pages.append(txt)
    return '\n\n'.join(pages).strip()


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


def extract_text_from_document(file_name: str, file_bytes: bytes, language_hint: str = 'auto') -> dict:
    suffix = Path(file_name).suffix.lower()

    try:
        if suffix == '.pdf':
            text = _extract_text_from_pdf(file_bytes)
            if not text:
                text = _ocr_scanned_pdf_with_tesseract(file_bytes, language_hint)
        elif suffix in {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}:
            text = _ocr_image_with_tesseract(file_bytes, language_hint)
        else:
            return {'ok': False, 'error': 'Unsupported file format. Use PDF or image files.'}

        text = _normalize_text(text)
        if not text:
            return {'ok': False, 'error': 'No readable text was detected in the uploaded file.'}

        return {'ok': True, 'text': text}
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}
