"""
Document Translator — AI services.
Extracts text from .docx / .pdf and translates via DeepSeek.
All public functions return {'ok': bool, 'content': str, 'error': str|None}
"""
import io
import logging

from apps.credits import llm

logger = logging.getLogger(__name__)

_TIMEOUT       = 90          # seconds per DeepSeek call
_MAX_CHUNK_WORDS = 1500      # ~2 000 tokens per chunk


# ─────────────────────────────────────────────────────
#  Text extraction
# ─────────────────────────────────────────────────────

def extract_text_from_docx(file_obj) -> str:
    """Extract paragraphs from a .docx file object."""
    from docx import Document
    doc   = Document(file_obj)
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    return '\n\n'.join(paras)


def extract_text_from_pdf(file_obj) -> str:
    """Extract text from a .pdf file object using PyMuPDF."""
    import fitz  # PyMuPDF
    data  = file_obj.read()
    pdf   = fitz.open(stream=data, filetype='pdf')
    pages = [page.get_text().strip() for page in pdf if page.get_text().strip()]
    return '\n\n'.join(pages)


def count_chunks(text: str) -> int:
    """How many AI calls (= billing units) translating `text` takes."""
    return len(_chunk_text(text))


# ─────────────────────────────────────────────────────
#  Chunking
# ─────────────────────────────────────────────────────

def _split_long_paragraph(para: str, max_words: int) -> list:
    """A paragraph longer than max_words (e.g. PDF text without blank lines) is cut at word boundaries."""
    words = para.split()
    return [' '.join(words[i:i + max_words]) for i in range(0, len(words), max_words)] or [para]


def _chunk_text(text: str, max_words: int = _MAX_CHUNK_WORDS) -> list:
    """Split text into chunks of at most max_words, on paragraph boundaries where possible."""
    paragraphs = []
    for para in text.split('\n\n'):
        paragraphs += _split_long_paragraph(para, max_words) if len(para.split()) > max_words else [para]
    chunks, current, count = [], [], 0

    for para in paragraphs:
        words = len(para.split())
        if count + words > max_words and current:
            chunks.append('\n\n'.join(current))
            current, count = [para], words
        else:
            current.append(para)
            count += words

    if current:
        chunks.append('\n\n'.join(current))

    return chunks or [text]


# ─────────────────────────────────────────────────────
#  Translation
# ─────────────────────────────────────────────────────

def translate_document(text: str, source_lang: str, target_lang: str) -> dict:
    """
    Translate a full document text using DeepSeek.
    Splits large texts into chunks to stay within token limits.
    Returns {'ok': bool, 'content': str, 'error': str|None}
    """
    src_name = 'Arabic'  if source_lang == 'ar' else 'English'
    tgt_name = 'Arabic'  if target_lang == 'ar' else 'English'

    chunks            = _chunk_text(text)
    translated_chunks = []

    for i, chunk in enumerate(chunks):
        system = (
            f"You are a professional translator specialising in {src_name}–{tgt_name} translation. "
            f"Translate the following text accurately from {src_name} to {tgt_name}. "
            f"Preserve paragraph structure and formatting exactly. "
            f"Do NOT add any explanations, footnotes, or commentary. "
            f"Output ONLY the translated text."
        )
        res = llm.chat(system, chunk, temperature=0.1, max_tokens=6000, timeout=_TIMEOUT)
        if not res['ok']:
            logger.error('Translation failed on chunk %d/%d: %s', i + 1, len(chunks), res['error'])
            return {'ok': False, 'content': '', 'error': res['error']}
        translated_chunks.append(res['content'])

    return {'ok': True, 'content': '\n\n'.join(translated_chunks), 'error': None}


# ─────────────────────────────────────────────────────
#  Output builders
# ─────────────────────────────────────────────────────

def build_docx(text: str) -> bytes:
    """Return translated text as a .docx file (bytes)."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    # Remove default empty paragraph
    for element in doc.paragraphs:
        element._element.getparent().remove(element._element)

    for para_text in text.split('\n\n'):
        para_text = para_text.strip()
        if para_text:
            p = doc.add_paragraph(para_text)
            for run in p.runs:
                run.font.size = Pt(12)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
