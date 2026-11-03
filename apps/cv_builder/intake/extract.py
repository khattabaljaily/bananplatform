"""Read text out of uploaded files (PDF, DOCX, images via OCR) for the intake pipeline."""
from django.utils.translation import gettext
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
            from apps.ocr_tools.services import extract_text_locally     # the CV builder's own engine (DeepSeek / Tesseract)
            res = extract_text_locally(name, data, language_hint)
            if not res['ok']:
                return {'ok': False, 'error': res['error']}
            text = res['text']
    except Exception:
        return {'ok': False, 'error': gettext('Could not read this file. Make sure it is not corrupted or password-protected.')}
    text = (text or '').strip()
    if not text:
        return {'ok': False, 'error': gettext('No readable text was found in this file.')}
    return {'ok': True, 'text': text[:MAX_TEXT_CHARS]}


IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
MIN_TEXT_LAYER_CHARS = 80     # a PDF with less selectable text than this is treated as a scan
MIN_OCR_CONFIDENCE = 60       # mean Tesseract word confidence below this = unreliable (fallback path only)
MIN_OCR_WORDS = 15


def kind_of(name: str) -> str:
    """'image' | 'pdf' | 'docx' | 'other' from the file name."""
    ext = Path(name or '').suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return 'image'
    return {'.pdf': 'pdf', '.docx': 'docx'}.get(ext, 'other')


def pdf_text_layer(data: bytes) -> str:
    """Selectable text of a PDF (empty for scans). Never OCRs."""
    try:
        import fitz
        with fitz.open(stream=data, filetype='pdf') as doc:
            return '\n'.join(page.get_text() for page in doc).strip()
    except Exception:
        return ''


def ocr_quick(jpeg: bytes, lang: str = 'eng') -> str:
    """Fast local OCR of one image, used only to screen for passports before anything leaves the server."""
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(io.BytesIO(jpeg)), lang=lang) or ''
    except Exception:
        return ''


MRZ_WHITELIST = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<'


def mrz_text(name: str, raw: bytes, max_pages: int = 4) -> str:
    """
    Local OCR aimed only at a passport's machine-readable zone. Works from the ORIGINAL file at high resolution
    (the copy sent to the AI is downscaled and too small for the two MRZ lines), on the bottom of every page,
    restricted to the MRZ alphabet. Used to screen uploads so passports are recognised and parsed on this server.
    """
    try:
        import pytesseract
        from PIL import Image, ImageOps
        pages = []
        if kind_of(name) == 'pdf':
            import fitz
            doc = fitz.open(stream=raw, filetype='pdf')
            for i in range(min(len(doc), max_pages)):
                pix = doc[i].get_pixmap(matrix=fitz.Matrix(3, 3))
                pages.append(Image.frombytes('RGB', (pix.width, pix.height), pix.samples))
        else:
            pages.append(ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert('RGB'))
        out = []
        for page in pages:
            w, h = page.size
            for top in (0.62, 0.45):                         # the MRZ sits at the very bottom of the photo page
                strip = ImageOps.autocontrast(page.crop((0, int(h * top), w, h)).convert('L'))
                if strip.width < 2200:
                    scale = 2200 / strip.width
                    strip = strip.resize((2200, int(strip.height * scale)), Image.LANCZOS)
                out.append(pytesseract.image_to_string(
                    strip, lang='eng', config=f'--psm 6 -c tessedit_char_whitelist={MRZ_WHITELIST}'))
        return '\n'.join(out)
    except Exception:
        return ''


def ocr_with_confidence(images: list[bytes], lang: str = 'ara+eng') -> tuple[str, float, int]:
    """Local OCR of every image → (text, mean word confidence 0-100, word count). Fallback when AI reading is off."""
    try:
        import pytesseract
        from PIL import Image
        texts, confs = [], []
        for jpeg in images:
            d = pytesseract.image_to_data(Image.open(io.BytesIO(jpeg)), lang=lang, output_type=pytesseract.Output.DICT)
            words = [(w, float(c)) for w, c in zip(d['text'], d['conf']) if w.strip() and float(c) >= 0]
            texts.append(' '.join(w for w, _ in words))
            confs += [c for _, c in words]
        text = '\n'.join(texts).strip()
        return text, (sum(confs) / len(confs) if confs else 0.0), len(confs)
    except Exception:
        return '', 0.0, 0
