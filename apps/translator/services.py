"""
Document Translator — text extraction, and the translation itself through enjaz-docai (Claude Opus).
All public functions return {'ok': bool, 'content': str, 'error': str|None}
"""
import io
import logging
import os
import re

from django.conf import settings

from enjaz_docai import translate as docai_translate

from apps.core import languages
from apps.credits import claude, docai_bridge  # noqa: F401  (claude: the client docai_bridge.chat calls)

from apps.core import textdoc

from . import document

logger = logging.getLogger(__name__)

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
#  Translation: enjaz-docai on Claude Opus (apps/credits/docai_bridge.py), charged under the job's service
# ─────────────────────────────────────────────────────

DISCLAIMER = 'Machine translation – not a certified or legally valid translation.'      # msgid; printed in the target language
PREMIUM_MAX_PAGES = docai_bridge.MAX_PAGES


def translate_document(source: dict, source_lang: str, target_lang: str) -> dict:
    """Standard: the whole document (enjaz_docai.source: the PDF itself, or a .docx's text) in one call, as plain text.
    Returns {'ok', 'content', 'error'}."""
    if docai_bridge.api_enabled():
        return docai_bridge.api_text('translate_document', source=source, source_language=source_lang, target_language=target_lang)
    return docai_translate.translate_document(docai_bridge.chat, source, source_lang, target_lang)


def translate_formatted(source: dict, source_lang: str, target_lang: str) -> dict:
    """Formatted PDF: the same, laid out with headings, lists and tables marked for the clean PDF."""
    if docai_bridge.api_enabled():
        return docai_bridge.api_text('translate_formatted', source=source, source_language=source_lang, target_language=target_lang)
    return docai_translate.translate_document(docai_bridge.chat, source, source_lang, target_lang, formatted=True)


def translate_premium(pdf_bytes: bytes, source_lang: str, target_lang: str) -> dict:
    """The original design rebuilt page by page. Returns {'ok', 'pdf', 'text', 'design', 'error'}; all pages must succeed."""
    from django.db import close_old_connections
    if docai_bridge.api_enabled():
        result = docai_bridge.api_run('translate_premium', raw=docai_bridge.first_pages(pdf_bytes), name='document.pdf',
                                      source_language=source_lang, target_language=target_lang,
                                      disclaimer=languages.text_in(target_lang, DISCLAIMER))
        if not result['ok']:
            return {'ok': False, 'error': result['error']}
        job = result['job']
        return {'ok': True, 'pdf': result['files']['result.pdf'], 'text': job['text'], 'design': job['design'], 'error': None}
    return docai_translate.translate_premium(
        docai_bridge.chat, docai_bridge.first_pages(pdf_bytes), source_lang, target_lang,
        disclaimer=languages.text_in(target_lang, DISCLAIMER), thread_cleanup=close_old_connections,
        workers=docai_bridge.premium_workers())


def pdf_page_count(pdf_bytes: bytes) -> int:
    return docai_bridge.pdf_pages(pdf_bytes)


# The engine's steps, kept reachable from here (enjaz-docai is the engine; these bind it to this app's client).
from enjaz_docai.pagedesign import (  # noqa: E402,F401
    _clean_html, _crop_from_pdf, _offline_fetcher, _page_document, _page_pdf, _snap_to_graphic, _text_outside, render_pages)
_premium_system = docai_translate._premium_system


def _glossary(pages: list, source_lang: str, target_lang: str) -> str:
    """One shared spelling for every name in the document, so pages translated separately never disagree."""
    return docai_translate.glossary(docai_bridge.chat, pages, source_lang, target_lang)


def _translate_page(page: dict, source_lang: str, target_lang: str, glossary: str = '', pdf_bytes: bytes = b'') -> dict:
    return docai_translate._translate_page(docai_bridge.chat, page, source_lang, target_lang, glossary, pdf_bytes,
                                           languages.text_in(target_lang, DISCLAIMER))


# ─────────────────────────────────────────────────────
#  Text → PDF (formatted tier and the standard tier's PDF download)
# ─────────────────────────────────────────────────────

def render_text_pdf(text: str, target_lang: str, title: str) -> bytes:
    from django.template.loader import render_to_string
    from weasyprint import HTML
    html_str = render_to_string('core/textdoc/pdf.html', {
        'title':    title,
        'lang':     target_lang,
        'rtl':      languages.is_rtl(target_lang),
        'blocks':   textdoc.parse(text),
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
    })
    return HTML(string=html_str).write_pdf()
