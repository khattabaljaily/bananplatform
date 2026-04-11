"""
CV Analyzer — AI services.
Extracts text from .docx / .pdf and analyzes via DeepSeek.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_API_URL = settings.DEEPSEEK_API_URL
_MODEL   = settings.DEEPSEEK_MODEL
_HEADERS = {
    'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
    'Content-Type':  'application/json',
}
_TIMEOUT = 90


# ─────────────────────────────────────────────────────
#  Text extraction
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
#  Analyze CV
# ─────────────────────────────────────────────────────

def analyze_cv(cv_text: str, job_title: str = '', output_lang: str = 'ar') -> dict:
    """
    Analyze a CV using DeepSeek.
    Returns {'ok': True, 'content': str} or {'ok': False, 'error': str}.
    """
    # Truncate very long CVs
    words = cv_text.split()
    if len(words) > 4000:
        cv_text = ' '.join(words[:4000]) + '\n\n[... truncated ...]'

    job_context = f'للوظيفة: {job_title}' if job_title and output_lang == 'ar' else (f'for the role: {job_title}' if job_title else '')

    if output_lang == 'ar':
        lang_instruction = (
            'اكتب التحليل كاملاً باللغة العربية. لا تكتب أي كلمة بالإنجليزية، '
            'بما في ذلك عناوين الأقسام.'
        )
        sections = (
            '## التقييم العام\n'
            'ابدأ بجملة تقييم مختصرة ثم أعطِ درجة من 10 بالصيغة: **X / 10**\n\n'
            '## نقاط القوة\n'
            'قائمة نقطية بأبرز ما يميز السيرة الذاتية.\n\n'
            '## نقاط الضعف\n'
            'قائمة نقطية بأبرز الثغرات أو النقاط التي تضعف السيرة.\n\n'
            '## اقتراحات التحسين\n'
            'قائمة نقطية بتوصيات عملية وقابلة للتنفيذ لتطوير السيرة الذاتية.\n\n'
            '## الخلاصة\n'
            'فقرة ختامية مختصرة (2-3 جمل).'
        )
    else:
        lang_instruction = 'Write the full analysis in English.'
        sections = (
            '## Overall Rating\n'
            'Start with a brief assessment sentence, then give a score: **X / 10**\n\n'
            '## Strengths\n'
            'Bullet list of the CV\'s strongest points.\n\n'
            '## Weaknesses\n'
            'Bullet list of gaps or weak areas in the CV.\n\n'
            '## Improvement Suggestions\n'
            'Bullet list of actionable, concrete recommendations.\n\n'
            '## Conclusion\n'
            'A brief closing paragraph (2-3 sentences).'
        )

    system_prompt = (
        f'You are an expert career coach and HR specialist. {lang_instruction} '
        'Format your response using clean Markdown exactly as structured below. '
        'Do NOT add any preamble like "Here is the analysis" — go straight to the content.\n\n'
        f'Required structure:\n{sections}'
    )

    user_msg = f'Analyze the following CV{" " + job_context if job_context else ""}:\n\n{cv_text}'

    payload = {
        'model': _MODEL,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user',   'content': user_msg},
        ],
        'temperature': 0.4,
        'max_tokens':  2000,
    }

    try:
        resp = requests.post(_API_URL, json=payload, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
        content = resp.json()['choices'][0]['message']['content'].strip()
        return {'ok': True, 'content': content}
    except Exception as exc:
        logger.exception('DeepSeek cv_analyze failed')
        return {'ok': False, 'error': str(exc)}
