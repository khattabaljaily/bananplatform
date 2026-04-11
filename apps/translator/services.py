"""
Document Translator — AI services.
Extracts text from .docx / .pdf and translates via DeepSeek.
All public functions return {'ok': bool, 'content': str, 'error': str|None}
"""
import io
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_API_URL  = settings.DEEPSEEK_API_URL
_MODEL    = settings.DEEPSEEK_MODEL
_HEADERS  = {
    'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
    'Content-Type':  'application/json',
}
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


# ─────────────────────────────────────────────────────
#  Chunking
# ─────────────────────────────────────────────────────

def _chunk_text(text: str, max_words: int = _MAX_CHUNK_WORDS) -> list:
    """Split text into chunks by paragraphs so each chunk ≤ max_words."""
    paragraphs = text.split('\n\n')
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
        payload = {
            'model':       _MODEL,
            'temperature': 0.1,
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user',   'content': chunk},
            ],
        }
        try:
            resp = requests.post(_API_URL, headers=_HEADERS, json=payload, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            translated_chunks.append(data['choices'][0]['message']['content'].strip())
        except requests.Timeout:
            logger.error('DeepSeek timeout on chunk %d/%d', i + 1, len(chunks))
            return {'ok': False, 'content': '', 'error': 'Request timed out. Try with a smaller file.'}
        except requests.HTTPError as e:
            logger.error('DeepSeek HTTP error: %s', e)
            return {'ok': False, 'content': '', 'error': f'API error: {e.response.status_code}'}
        except Exception as e:
            logger.exception('DeepSeek unexpected error on chunk %d', i)
            return {'ok': False, 'content': '', 'error': str(e)}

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
