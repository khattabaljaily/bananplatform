"""
Document Summarizer — AI services.
Extracts text from .docx / .pdf and summarizes via DeepSeek.
"""
import io
import logging

from apps.credits import llm

logger = logging.getLogger(__name__)

_TIMEOUT = 90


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

_LENGTH_INSTRUCTIONS = {
    'short': (
        'Provide a brief summary using **3-5 bullet points** only. '
        'Each bullet must start with a bold keyword followed by a short explanation.'
    ),
    'medium': (
        'Provide a structured summary with:\n'
        '- A short introductory paragraph (2-3 sentences)\n'
        '- A "## {key_points}" section with 4-6 bullet points\n'
        '- A "## {conclusion}" section with 1-2 sentences'
    ),
    'detailed': (
        'Provide a comprehensive structured summary with clearly titled sections using ## headings. '
        'Each section should have bullet points or short paragraphs. '
        'Include: main topic, key ideas, important details, and a final conclusion.'
    ),
}

_HEADINGS = {                      # section titles are written in the summary's language too
    'ar': {'key_points': 'النقاط الرئيسية', 'conclusion': 'الخاتمة'},
    'en': {'key_points': 'Key Points', 'conclusion': 'Conclusion'},
}

_LANG_INSTRUCTIONS = {
    'ar': 'Write the summary in Arabic.',
    'en': 'Write the summary in English.',
}


def summarize_document(text: str, length: str = 'medium', output_lang: str = 'ar') -> dict:
    """
    Summarize text using DeepSeek.
    Returns {'ok': True, 'content': str} or {'ok': False, 'error': str}.
    """
    length_inst = _LENGTH_INSTRUCTIONS.get(length, _LENGTH_INSTRUCTIONS['medium']).format(**_HEADINGS.get(output_lang, _HEADINGS['ar']))
    if output_lang == 'ar':
        length_inst += ' Write every heading in Arabic as well, never in English.'
    lang_inst   = _LANG_INSTRUCTIONS.get(output_lang, _LANG_INSTRUCTIONS['ar'])

    # If text is very long, truncate to ~6000 words to keep within context limits
    words = text.split()
    if len(words) > 6000:
        text = ' '.join(words[:6000]) + '\n\n[... text truncated for summarization ...]'

    system_prompt = (
        'You are a professional document summarizer. '
        f'{lang_inst} '
        'Format your response using clean Markdown: use ## for section headings, '
        '**bold** for important terms, and - for bullet points. '
        f'{length_inst} '
        'Do not add any preamble like "Here is the summary" — go straight to the content.'
    )

    result = llm.chat(system_prompt, f'Summarize the following document:\n\n{text}',
                      temperature=0.3, max_tokens=2000, timeout=_TIMEOUT)
    if result['ok']:
        return {'ok': True, 'content': result['content']}
    return {'ok': False, 'error': result['error']}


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
