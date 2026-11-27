"""
Document Summarizer — text extraction, the summary itself through enjaz-docai (Claude Opus), and its outputs.
"""
import io
import json
import logging
import os
import re

from django.conf import settings

from enjaz_docai import summarize as docai_summarize

from apps.core import branding, languages, textdoc
from apps.credits import claude, docai_bridge  # noqa: F401  (claude: the client docai_bridge.chat calls)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────
#  Text extraction  (reuse translator helpers)
# ─────────────────────────────────────────────────────

def extract_text_from_docx(file_obj) -> str:
    from docx import Document
    doc   = Document(file_obj)
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    return '\n\n'.join(paras)


def extract_text_from_pdf(file_obj) -> str:
    import fitz
    data  = file_obj.read()
    pdf   = fitz.open(stream=data, filetype='pdf')
    pages = [page.get_text().strip() for page in pdf if page.get_text().strip()]
    return '\n\n'.join(pages)


# ─────────────────────────────────────────────────────
#  Summarize
# ─────────────────────────────────────────────────────

def summarize_document(source: dict, length: str = 'medium', output_lang: str = 'ar') -> dict:
    """Standard summary of the whole document (enjaz_docai.source: the PDF itself, or text) in one call, as plain text.
    Returns {'ok', 'content'} or {'ok': False, 'error'}."""
    if docai_bridge.api_enabled():
        return docai_bridge.api_text('summarize_document', source=source, length=length,
                                     target_language=languages.supported(output_lang, 'ar'))
    return docai_summarize.summarize_document(docai_bridge.chat, source, length=length,
                                              output_lang=languages.supported(output_lang, 'ar'), tier='standard')


def summarize_with_claude(source: dict, length: str, output_lang: str, premium: bool) -> dict:
    """Formatted tier (Markdown), or premium (Opus at high effort, precise on every figure)."""
    if docai_bridge.api_enabled():
        return docai_bridge.api_text('summarize_premium' if premium else 'summarize_formatted', source=source, length=length,
                                     target_language=languages.supported(output_lang, 'ar'))
    return docai_summarize.summarize_document(docai_bridge.chat, source, length=length,
                                              output_lang=languages.supported(output_lang, 'ar'),
                                              tier='premium' if premium else 'formatted')


# ─────────────────────────────────────────────────────
#  Build downloadable .docx
# ─────────────────────────────────────────────────────

def build_docx(text: str) -> bytes:
    from docx import Document
    from docx.shared import Pt
    doc  = Document()
    for line in text.split('\n'):
        p = doc.add_paragraph(line)
        p.style.font.size = Pt(12)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ─────────────────────────────────────────────────────
#  PDF and Word output (formatted + premium tiers)
# ─────────────────────────────────────────────────────

def _body_html(job) -> str:
    import markdown as md
    html = md.markdown(job.summary_text, extensions=['tables', 'nl2br'])
    if job.output_lang != 'en':                       # drop an English " | gloss" the model may add after a heading
        html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', html)
    return html


def _title(job) -> str:
    return os.path.splitext(job.original_filename)[0] if job.original_filename != 'pasted_text.txt' else 'Summary'


def render_formatted_pdf(job) -> bytes:
    """The summary as the platform's clean report PDF (also what the standard tier's PDF button downloads)."""
    from django.template.loader import render_to_string
    from weasyprint import HTML
    html_str = render_to_string('summarizer/pdf.html', {
        'lang':     job.output_lang,
        'dir':      languages.direction(job.output_lang),
        'title':    _title(job),
        'date':     job.created_at.strftime('%Y-%m-%d'),
        'content':  _body_html(job),
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
        **branding.document_brand(job.user, job.output_lang),
    })
    return HTML(string=html_str).write_pdf()


_PREMIUM_CSS = """
.sm-band{background-color:#4c2a9a;color:#ffffff;padding:9mm 12mm 8mm}
.sm-eyebrow{font-size:8pt;color:#d9ccff;margin:0 0 2mm}
.sm-title{font-size:21pt;font-weight:700;color:#ffffff;margin:0}
.sm-meta{font-size:8.5pt;color:#e9e2ff;margin:3mm 0 0}
.sm-body{padding:8mm 12mm 6mm;font-size:10.5pt;color:#1c1733}
.sm-body h1,.sm-body h2{font-size:13pt;font-weight:700;color:#4c2a9a;border-bottom:1.5px solid #d9ccff;padding-bottom:1.5mm;margin:6mm 0 2.5mm}
.sm-body h3{font-size:11pt;font-weight:700;color:#1c1733;margin:4mm 0 1.5mm}
.sm-body p{margin:0 0 2.5mm;line-height:1.7}
.sm-body ul,.sm-body ol{margin:1mm 0 3mm;padding:0 6mm}
.sm-body li{margin-bottom:1.2mm;line-height:1.65}
.sm-body table{width:100%;border-collapse:collapse;margin:3mm 0 4mm;font-size:9.5pt}
.sm-body th{background-color:#f0ebfc;color:#4c2a9a;font-weight:700;padding:2mm 3mm;border:1px solid #d9ccff}
.sm-body td{padding:2mm 3mm;border:1px solid #e5def8}
.sm-foot{border-top:1px solid #d9ccff;padding:3mm 12mm;font-size:7.5pt;color:#8a86a0}
"""


def premium_design(job) -> dict:
    """The designed summary page (HTML + CSS): the source of both the premium PDF and its Word copy."""
    from django.utils.html import escape
    lang = job.output_lang
    doc_brand = branding.document_brand(job.user, lang)
    eyebrow = f"{languages.text_in(lang, 'AI Summary')} · {doc_brand['brand_name'] if doc_brand['brand_own'] else languages.text_in(lang, 'Enjaz Platform')}"
    if lang == 'en':
        eyebrow = eyebrow.upper()
    foot = languages.text_in(lang, 'Generated by AI. Please verify sensitive information before relying on it.')
    html = (f'<div class="sm-page"><div class="sm-band"><p class="sm-eyebrow">{eyebrow}</p>'
            f'<p class="sm-title">{escape(_title(job))}</p>'
            f'<p class="sm-meta">{job.created_at.strftime("%Y-%m-%d")}</p></div>'
            f'<div class="sm-body">{_body_html(job)}</div><div class="sm-foot">{foot}</div></div>')
    return {'css': _PREMIUM_CSS, 'html': html, 'dir': languages.direction(lang), 'lang': lang,
            'w_mm': 210, 'h_mm': 297, 'note': ''}


def render_premium_pdf(design: dict) -> bytes:
    """The designed page as a (multi-page when the summary is long) A4 PDF."""
    from weasyprint import HTML
    font_dir = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo')
    doc = (
        f'<!DOCTYPE html><html lang="{design["lang"]}" dir="{design["dir"]}"><head><meta charset="UTF-8"><style>'
        f"@font-face{{font-family:'Cairo';font-weight:400;src:url('file://{font_dir}/Cairo-Regular.ttf')}}"
        f"@font-face{{font-family:'Cairo';font-weight:600;src:url('file://{font_dir}/Cairo-SemiBold.ttf')}}"
        f"@font-face{{font-family:'Cairo';font-weight:700;src:url('file://{font_dir}/Cairo-Bold.ttf')}}"
        "@page{size:A4;margin:0 0 14mm 0;@bottom-center{content:counter(page) ' / ' counter(pages);"
        "font:8pt 'Cairo',sans-serif;color:#8a86a0}}"
        "*{box-sizing:border-box}html,body{margin:0;padding:0}body{font-family:'Cairo',Arial,sans-serif}"
        f'{design["css"]}</style></head><body dir="{design["dir"]}">{design["html"]}</body></html>')
    return HTML(string=doc).write_pdf()


def summary_markup(text: str) -> str:
    """The Markdown summary as the light markup of core.textdoc (headings, bullets, numbers, tables)."""
    out = []
    for line in text.replace('\r\n', '\n').split('\n'):
        raw = line.strip()
        if re.fullmatch(r'\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?', raw):      # table separator row
            continue
        raw = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda m: m.group(1) or m.group(2), raw)
        raw = re.sub(r'(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)', r'\1', raw)
        raw = re.sub(r'^[*+]\s+', '- ', raw)
        out.append(raw)
    return '\n'.join(out)


def build_word(job) -> bytes:
    """Premium: Word in the design of the PDF. Formatted/standard: structured Word (headings, lists, tables), right-to-left for Arabic and Persian."""
    from apps.core import design_docx
    from apps.core.textdoc_docx import build_docx as build_structured
    if job.design:
        try:
            return design_docx.build([json.loads(job.design)])
        except Exception:
            logger.exception('Design Word export failed for summary %s; falling back to structured text', job.pk)
    return build_structured(summary_markup(job.summary_text), languages.is_rtl(job.output_lang))
