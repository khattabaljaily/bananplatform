"""
Document Translator — AI services.
Extracts text from .docx / .pdf and translates via DeepSeek.
All public functions return {'ok': bool, 'content': str, 'error': str|None}
"""
import logging

from apps.credits import llm

from apps.core import textdoc

from . import document

logger = logging.getLogger(__name__)

_TIMEOUT       = 90          # seconds per DeepSeek call
_MAX_CHUNK_WORDS = 1500      # ~2 000 tokens per chunk


# ─────────────────────────────────────────────────────
#  Text extraction
# ─────────────────────────────────────────────────────

def extract_text_from_docx(file_obj) -> str:
    """Text of a .docx, keeping headings, lists and tables as light markup."""
    return document.extract_docx(file_obj)


def extract_text_from_pdf(file_obj) -> str:
    """Text of a .pdf, one paragraph per text block."""
    return textdoc.extract_pdf(file_obj)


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
            f"You are a professional {src_name}-to-{tgt_name} translator. Translate the user's text into natural, "
            f"fluent {tgt_name} that reads as if it were written in {tgt_name}, keeping the exact meaning and tone.\n"
            f"Keep the structure exactly: the same paragraphs, blank lines and line breaks, in the same order. "
            f"Lines may start with markup that must be kept unchanged: '#', '##' or '###' (headings), '- ' (bullet), "
            f"'1. ' (numbered item), and table rows written as '| cell | cell |' with the same number of cells. "
            f"Translate only the text after or between those markers.\n"
            f"Keep numbers, dates, amounts, codes, URLs and email addresses as they are; transliterate personal names. "
            f"Do NOT add explanations, notes or commentary. Output ONLY the translation."
        )
        res = llm.chat(system, chunk, temperature=0.1, max_tokens=6000, timeout=_TIMEOUT)
        if not res['ok']:
            logger.error('Translation failed on chunk %d/%d: %s', i + 1, len(chunks), res['error'])
            return {'ok': False, 'content': '', 'error': res['error']}
        translated_chunks.append(res['content'])

    return {'ok': True, 'content': '\n\n'.join(translated_chunks), 'error': None}
