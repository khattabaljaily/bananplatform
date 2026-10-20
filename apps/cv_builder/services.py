"""
DeepSeek AI service for CV Builder.
All public functions return a dict: {'ok': bool, 'data': ..., 'error': str|None}
"""

import json
import logging
import time
import requests
from django.conf import settings

from apps.credits.usage import record_usage

logger = logging.getLogger(__name__)

_TIMEOUT = 30   # seconds
_RETRIES = 2    # extra attempts on timeouts / 429 / 5xx


def _headers() -> dict:
    # Read at call time so settings overrides (and tests) take effect.
    return {
        'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
        'Content-Type': 'application/json',
    }


def _normalize_lang_code(language: str | None) -> str:
    return 'ar' if (language or '').lower().startswith('ar') else 'en'


def _language_instruction(language: str | None, json_mode: bool = False) -> str:
    lang_code = _normalize_lang_code(language)
    lang_name = 'Arabic' if lang_code == 'ar' else 'English'
    if json_mode:
        return (
            f"IMPORTANT: Write all human-readable values in {lang_name}. "
            "Keep JSON keys exactly as requested in English."
        )
    return f"IMPORTANT: Write the final output in {lang_name} only."


# ─────────────────────────────────────────────────────
#  Internal helper
# ─────────────────────────────────────────────────────
def _chat(system_prompt: str, user_prompt: str, temperature: float = 0.7, timeout: int = _TIMEOUT) -> dict:
    if not settings.DEEPSEEK_API_KEY:
        logger.error('DEEPSEEK_API_KEY is not configured')
        return {'ok': False, 'content': '', 'tokens': 0, 'error': 'AI service is not configured.'}

    payload = {
        'model': settings.DEEPSEEK_MODEL,
        'temperature': temperature,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user',   'content': user_prompt},
        ],
    }
    error = 'Unknown error'
    for attempt in range(_RETRIES + 1):
        try:
            resp = requests.post(settings.DEEPSEEK_API_URL, headers=_headers(), json=payload, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < _RETRIES:
                logger.warning('DeepSeek transient HTTP %s (attempt %s)', resp.status_code, attempt + 1)
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            data = resp.json()
            content = data['choices'][0]['message']['content'].strip()
            usage   = data.get('usage', {})
            tokens  = usage.get('total_tokens', 0)
            record_usage(settings.DEEPSEEK_MODEL, usage, success=True)
            return {'ok': True, 'content': content, 'tokens': tokens, 'error': None}
        except requests.Timeout:
            logger.error('DeepSeek API timeout (attempt %s)', attempt + 1)
            error = 'Request timed out. Please try again.'
            if attempt < _RETRIES:
                continue
        except requests.HTTPError as e:
            logger.error('DeepSeek API HTTP error: %s', e)
            record_usage(settings.DEEPSEEK_MODEL, None, success=False)
            return {'ok': False, 'content': '', 'tokens': 0, 'error': f'API error: {e.response.status_code}'}
        except Exception as e:
            logger.exception('DeepSeek unexpected error')
            record_usage(settings.DEEPSEEK_MODEL, None, success=False)
            return {'ok': False, 'content': '', 'tokens': 0, 'error': str(e)}
    record_usage(settings.DEEPSEEK_MODEL, None, success=False)
    return {'ok': False, 'content': '', 'tokens': 0, 'error': error}


# ─────────────────────────────────────────────────────
#  1. Generate Professional Summary
# ─────────────────────────────────────────────────────
def generate_summary(job_title: str, years_exp: str, skills: list[str], tone: str = 'professional', language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer. Write concise, powerful professional summaries "
        "that pass ATS filters and impress hiring managers. "
        "Use active verbs. Keep it 3-4 sentences. No first-person pronouns (no 'I'). "
        + _language_instruction(language)
    )
    user = (
        f"Write a professional CV summary for:\n"
        f"- Job Title: {job_title}\n"
        f"- Years of Experience: {years_exp}\n"
        f"- Key Skills: {', '.join(skills) if skills else 'not specified'}\n"
        f"- Tone: {tone}\n\n"
        "Return ONLY the summary text, no extra commentary."
    )
    return _chat(system, user, temperature=0.75)


# ─────────────────────────────────────────────────────
#  2. Generate Professional Headline
# ─────────────────────────────────────────────────────
def generate_headline(job_title: str, specialization: str = '', language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer. Generate a short, punchy professional headline (max 12 words). "
        + _language_instruction(language)
    )
    user = (
        f"Generate a professional headline for a {job_title}"
        + (f" specializing in {specialization}" if specialization else "")
        + ".\nReturn ONLY the headline, no extra text."
    )
    return _chat(system, user, temperature=0.7)


# ─────────────────────────────────────────────────────
#  3. Generate Work Experience Description
# ─────────────────────────────────────────────────────
def generate_exp_description(position: str, company: str, responsibilities: str = '', language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer. Convert job responsibilities into powerful bullet points "
        "using the STAR format (Situation, Task, Action, Result). "
        "Start each bullet with a strong action verb. "
        "Use ONLY numbers and facts the user provided; never invent figures, percentages, tools or team sizes. "
        "If no number was given, write the bullet without one. "
        "Return 4-5 bullet points. "
        + _language_instruction(language)
    )
    user = (
        f"Position: {position}\nCompany: {company}\n"
        + (f"Raw responsibilities: {responsibilities}\n" if responsibilities else "")
        + "\nReturn ONLY the bullet points, each on a new line starting with •."
    )
    return _chat(system, user, temperature=0.7)


# ─────────────────────────────────────────────────────
#  3b. Generate Project Description
# ─────────────────────────────────────────────────────
def generate_proj_description(project_name: str, role: str = '', language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer. Write a concise, impactful project description "
        "for a CV. Highlight the purpose, your contribution, technologies used, and outcomes. "
        "Return 2-3 sentences. "
        + _language_instruction(language)
    )
    user = (
        f"Project: {project_name}\n"
        + (f"Role: {role}\n" if role else "")
        + "\nReturn ONLY the description text, no bullet points."
    )
    return _chat(system, user, temperature=0.7)


# ─────────────────────────────────────────────────────
#  4. Suggest Skills
# ─────────────────────────────────────────────────────
def suggest_skills(job_title: str, existing_skills: list[str] = None, language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer and career coach. "
        "Suggest relevant skills that employers look for in job postings. "
        + _language_instruction(language, json_mode=True)
    )
    existing = ', '.join(existing_skills) if existing_skills else 'none'
    user = (
        f"Job Title: {job_title}\n"
        f"Already listed skills: {existing}\n\n"
        "Suggest 10 additional relevant skills (mix of technical and soft skills). "
        "Return ONLY a JSON array of strings, e.g. [\"Python\", \"Leadership\", ...]"
    )
    result = _chat(system, user, temperature=0.6)
    if result['ok']:
        try:
            # Extract JSON array from response
            text = result['content']
            start = text.find('[')
            end   = text.rfind(']') + 1
            skills = json.loads(text[start:end])
            result['skills'] = skills
        except Exception:
            result['skills'] = []
    return result


# ─────────────────────────────────────────────────────
#  5. ATS Score & Feedback
# ─────────────────────────────────────────────────────
def score_ats(resume_text: str, job_title: str, language: str = 'en') -> dict:
    system = (
        "You are an ATS (Applicant Tracking System) expert and professional CV reviewer. "
        "Evaluate CVs strictly and provide actionable feedback. "
        + _language_instruction(language, json_mode=True)
    )
    user = (
        f"Target Job Title: {job_title}\n\n"
        f"CV Content:\n{resume_text}\n\n"
        "Evaluate this CV for ATS compatibility and overall quality.\n"
        "Return a JSON object with:\n"
        "- score (0-100 integer)\n"
        "- grade (A/B/C/D/F)\n"
        "- strengths (array of 3 strings)\n"
        "- weaknesses (array of 3-5 strings)\n"
        "- improvements (array of 3-5 actionable suggestions)\n"
        "Return ONLY the JSON object."
    )
    result = _chat(system, user, temperature=0.3)
    if result['ok']:
        try:
            text  = result['content']
            start = text.find('{')
            end   = text.rfind('}') + 1
            data  = json.loads(text[start:end])
            result['ats'] = data
        except Exception:
            result['ats'] = {}
    return result


# ─────────────────────────────────────────────────────
#  6. Job Description Match
# ─────────────────────────────────────────────────────
def match_jd(resume_text: str, job_description: str, language: str = 'en') -> dict:
    system = (
        "You are an expert career coach and ATS specialist. "
        "Analyze how well a CV matches a specific job description. "
        + _language_instruction(language, json_mode=True)
    )
    user = (
        f"Job Description:\n{job_description}\n\n"
        f"CV Content:\n{resume_text}\n\n"
        "Analyze the match and return a JSON object with:\n"
        "- match_score (0-100 integer)\n"
        "- matched_keywords (array of strings)\n"
        "- missing_keywords (array of strings)\n"
        "- recommendation (string, 2-3 sentences)\n"
        "Return ONLY the JSON object."
    )
    result = _chat(system, user, temperature=0.3)
    if result['ok']:
        try:
            text  = result['content']
            start = text.find('{')
            end   = text.rfind('}') + 1
            result['match'] = json.loads(text[start:end])
        except Exception:
            result['match'] = {}
    return result


# ─────────────────────────────────────────────────────
#  7. Rewrite / Improve Text
# ─────────────────────────────────────────────────────
def rewrite_text(text: str, context: str = '', language: str = 'en') -> dict:
    system = (
        "You are an expert CV writer. Rewrite the provided text to be more professional, "
        "impactful, and ATS-friendly. Use strong action verbs, concise language, and "
        "quantify achievements where possible. "
        + _language_instruction(language)
    )
    user = (
        (f"Context: {context}\n\n" if context else '')
        + f"Rewrite this text:\n{text}\n\n"
        + "Return ONLY the rewritten text, no commentary."
    )
    return _chat(system, user, temperature=0.7)


# ─────────────────────────────────────────────────────
#  8. Parse Uploaded CV File (PDF / DOCX)
# ─────────────────────────────────────────────────────
def parse_uploaded_cv(text: str) -> dict:
    """
    Send raw CV text to DeepSeek and return structured JSON matching our models.
    Returns {'ok': bool, 'data': dict, 'error': str|None}
    """
    system = (
        "You are an expert CV parser. Extract all information from the provided CV text "
        "and return a single JSON object with this exact structure (omit fields that are not found):\n"
        "{\n"
        '  "title": "Resume title (job title or person name + role)",\n'
        '  "target_job_title": "Target job title if apparent",\n'
        '  "personal": {\n'
        '    "full_name": "", "headline": "", "summary": "",\n'
        '    "email": "", "phone": "", "location": "", "website": ""\n'
        '  },\n'
        '  "experiences": [{\n'
        '    "company": "", "position": "", "location": "",\n'
        '    "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD or null",\n'
        '    "is_current": false, "description": ""\n'
        '  }],\n'
        '  "educations": [{\n'
        '    "institution": "", "degree": "", "field": "",\n'
        '    "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD or null",\n'
        '    "grade": "", "description": ""\n'
        '  }],\n'
        '  "skills": [{"name": "", "category": "technical|soft|other", "level": 3}],\n'
        '  "languages": [{"name": "", "level": "basic|conversational|professional|native"}],\n'
        '  "certifications": [{\n'
        '    "name": "", "issuer": "", "issue_date": "YYYY-MM-DD",\n'
        '    "expiry_date": "YYYY-MM-DD or null", "credential_url": ""\n'
        '  }],\n'
        '  "projects": [{\n'
        '    "name": "", "role": "", "url": "",\n'
        '    "start_date": "YYYY-MM-DD or null", "end_date": "YYYY-MM-DD or null",\n'
        '    "description": ""\n'
        '  }],\n'
        '  "social_links": [{"platform": "linkedin|github|twitter|portfolio|behance|dribbble|other", "url": ""}]\n'
        "}\n"
        "Return ONLY valid JSON. No markdown, no explanation."
    )
    result = _chat(system, f"CV TEXT:\n\n{text[:12000]}", temperature=0.1, timeout=120)
    if result['ok']:
        try:
            content = result['content']
            start = content.find('{')
            end   = content.rfind('}') + 1
            result['data'] = json.loads(content[start:end])
        except Exception as e:
            logger.error('CV parse JSON decode error: %s', e)
            result['ok']   = False
            result['data'] = {}
            result['error'] = 'Could not parse AI response as JSON.'
    else:
        result['data'] = {}
    return result


# ─────────────────────────────────────────────────────
#  Intake: classify + extract one uploaded document
# ─────────────────────────────────────────────────────
DOC_TYPES = ('cv', 'academic', 'course', 'linkedin', 'other')


def extraction_system_prompt(source: str = 'document') -> str:
    """
    The extraction rules shared by every way of reading a document (text, speech transcript, image/scan):
    classify it, extract ONLY what is stated, never invent. `source`: 'document' | 'voice' | 'image'.
    """
    system = (
        "You read documents that a person uploads to build their resume and extract facts from them.\n"
        "First classify the document: cv (a resume/CV), academic (degree, diploma, transcript), "
        "course (course/training certificate), linkedin (LinkedIn profile export), other.\n"
        "Then extract ONLY what the document actually states. Never invent, guess or embellish. "
        "Use null or an empty string for anything not stated. Keep the document's own language.\n"
        "Place items like this: a degree/diploma goes to educations; a course or training certificate "
        "goes to certifications (issuer = the institute); jobs go to experiences.\n"
        "Dates: use YYYY-MM-DD, or YYYY-MM, or YYYY exactly as precise as the document is. Never add a month or day that is not written.\n"
        "Return ONE JSON object:\n"
        "{\n"
        '  "doc_type": "cv|academic|course|linkedin|other",\n'
        '  "title": "", "target_job_title": "",\n'
        '  "personal": {"full_name": "", "headline": "", "summary": "", "email": "", "phone": "", "location": "", "website": ""},\n'
        '  "experiences": [{"company": "", "position": "", "location": "", "start_date": "", "end_date": "", "is_current": false, "description": ""}],\n'
        '  "educations": [{"institution": "", "degree": "", "field": "", "start_date": "", "end_date": "", "grade": "", "description": ""}],\n'
        '  "skills": [{"name": "", "category": "technical|soft|other", "level": 3}],\n'
        '  "languages": [{"name": "", "level": "basic|conversational|professional|native"}],\n'
        '  "certifications": [{"name": "", "issuer": "", "issue_date": "", "expiry_date": "", "credential_url": ""}],\n'
        '  "projects": [{"name": "", "role": "", "url": "", "start_date": "", "end_date": "", "description": ""}],\n'
        '  "social_links": [{"platform": "linkedin|github|twitter|portfolio|behance|dribbble|other", "url": ""}]\n'
        "}\n"
        "Return ONLY valid JSON. No markdown, no explanation."
    )
    if source == 'voice':
        system += (
            "\nTHIS IS A SPEECH TRANSCRIPT of the person describing their career, not a written document. It may contain "
            "spoken dialect (e.g. Gulf/Sudanese/Egyptian Arabic), filler words, repetitions and recognition mistakes. "
            "Write every extracted text value in clear professional written language (Modern Standard Arabic for Arabic "
            "speech, standard English for English). Fix an obvious recognition error only when the intended word is clear. "
            "Never add facts that were not said. The doc_type is always \"cv\"."
        )
    if source == 'image':
        system += (
            "\nTHE DOCUMENT IS GIVEN AS IMAGE(S): a photo or a scan that may be rotated, skewed, shadowed, low resolution, "
            "right-to-left Arabic, or contain stamps and handwriting. Read it carefully and copy names, institutions, "
            "degrees, grades and dates exactly as printed (do not translate or normalise names). If something is illegible, "
            "leave it empty rather than guessing. Several images are consecutive pages of ONE document.\n"
            "PRIVACY: if the image is a passport, national ID card or residence permit, do NOT read it: return exactly "
            '{"doc_type": "passport"} and nothing else.'
        )
    return system


def parse_extraction(content: str) -> tuple[str, dict]:
    """Parse the model's JSON answer into (doc_type, data). Raises ValueError when it is unusable."""
    data = json.loads(content[content.find('{'):content.rfind('}') + 1])
    if not isinstance(data, dict):
        raise ValueError('not an object')
    doc_type = str(data.pop('doc_type', 'other')).lower()
    if doc_type == 'passport':
        return 'passport', {}
    return (doc_type if doc_type in DOC_TYPES else 'other'), data


def extract_document(text: str, filename: str = '', source: str = 'document') -> dict:
    """
    Classify one text document and extract everything useful for a resume in a single call.
    Returns {'ok', 'doc_type', 'data', 'error', 'tokens'}. Never used for passports.
    """
    result = _chat(extraction_system_prompt(source), f"FILE NAME: {filename}\n\nDOCUMENT TEXT:\n\n{text[:12000]}",
                   temperature=0.1, timeout=120)
    result['data'] = {}
    result['doc_type'] = 'other'
    if not result['ok']:
        return result
    try:
        result['doc_type'], result['data'] = parse_extraction(result['content'])
    except Exception as e:
        logger.error('Intake JSON decode error: %s', e)
        result.update(ok=False, error='Could not understand the AI response. Please try again.')
    return result


# ─────────────────────────────────────────────────────
#  Coach: turn the user's own answers into resume text (facts only)
# ─────────────────────────────────────────────────────
def _parse_json_object(content: str):
    try:
        obj = json.loads(content[content.find('{'):content.rfind('}') + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def polish_experience(position: str, company: str, existing: str, answers: list[dict], language: str = 'en') -> dict:
    """answers: [{'q': question, 'a': answer}] – only answered ones. Returns result with 'bullets' (list[str])."""
    system = (
        "You rewrite the bullet points of one job on a resume.\n"
        "RULES: use ONLY the facts in FACTS. Never add numbers, percentages, amounts, team sizes, tools, "
        "employers or achievements that are not in FACTS. If a detail is missing, leave it out instead of guessing. "
        "Write 3-5 bullets, each starting with a strong action verb, each under 25 words, no first person. "
        + _language_instruction(language, json_mode=True)
        + '\nReturn ONLY JSON: {"bullets": ["...", "..."]}'
    )
    qa = '\n'.join(f"- {a['q']}\n  {a['a']}" for a in answers)
    user = (
        f"Position: {position}\nCompany: {company}\n"
        f"EXISTING TEXT:\n{existing or '(none)'}\n\nANSWERS FROM THE USER:\n{qa}"
    )
    result = _chat(system, user, temperature=0.3)
    result['bullets'] = []
    if result['ok']:
        obj = _parse_json_object(result['content'])
        bullets = obj.get('bullets') if obj else None
        if isinstance(bullets, list):
            result['bullets'] = [str(b).strip() for b in bullets if str(b).strip()]
        else:
            result.update(ok=False, error='Could not understand the AI response. Please try again.')
    return result


def write_summary_from_facts(facts: str, answers: list[dict], language: str = 'en') -> dict:
    """Professional summary built only from the resume facts and the user's answers. Returns result with 'text'."""
    system = (
        "You write the professional summary of a resume: 3-4 sentences, no first person.\n"
        "RULES: use ONLY the facts in FACTS and the user's answers. Never invent years of experience, numbers, "
        "employers, skills or achievements. If something is missing, leave it out. "
        + _language_instruction(language, json_mode=True)
        + '\nReturn ONLY JSON: {"summary": "..."}'
    )
    qa = '\n'.join(f"- {a['q']}\n  {a['a']}" for a in answers)
    result = _chat(system, f"FACTS:\n{facts}\n\nANSWERS FROM THE USER:\n{qa}", temperature=0.3)
    result['text'] = ''
    if result['ok']:
        obj = _parse_json_object(result['content'])
        text = str((obj or {}).get('summary') or '').strip()
        if text:
            result['text'] = text
        else:
            result.update(ok=False, error='Could not understand the AI response. Please try again.')
    return result


# ─────────────────────────────────────────────────────
#  Design director: choose a look from the whitelisted options
# ─────────────────────────────────────────────────────
def pick_design(job: str, headline: str, years, language: str, options: dict) -> dict:
    """Ask the model to pick one value per design option. Returns result with 'raw' (JSON text)."""
    system = (
        "You are the art director for professional resumes. Choose a visual design that suits the person's "
        "profession and seniority: conservative for law/finance/academia, modern for tech, expressive for creative "
        "fields. Pick EXACTLY one value per key, only from the allowed values.\n"
        f"Allowed values: {json.dumps(options)}\n"
        'Return ONLY JSON like {"palette": "...", "font": "...", "layout": "...", "header": "...", '
        '"headings": "...", "skills": "...", "photo": "..."}.'
    )
    user = f"Job title: {job or 'unknown'}\nHeadline: {headline or ''}\nYears of experience: {years if years is not None else 'unknown'}\nResume language: {language}"
    return _chat(system, user, temperature=0.8, timeout=30)


# ─────────────────────────────────────────────────────
#  9. Generate Cover Letter
# ─────────────────────────────────────────────────────
def generate_cover_letter(name: str, position: str, company: str,
                          summary: str, exp_text: str,
                          skills_text: str, job_description: str,
                          language: str = 'en') -> dict:
    system = (
        "You are an expert career coach and professional cover letter writer. "
        "Write compelling, personalized cover letters that get interviews. "
        "Be specific, enthusiastic, and professional. No generic filler. "
        + _language_instruction(language)
    )
    user = (
        f"Write a cover letter for {name} applying for the position of {position} at {company}.\n\n"
        f"Candidate Profile:\n- Summary: {summary[:400] if summary else 'N/A'}\n"
        f"- Experience highlights: {exp_text[:600] if exp_text else 'N/A'}\n"
        f"- Key skills: {skills_text[:300] if skills_text else 'N/A'}\n\n"
        f"Job Description:\n{job_description[:1500]}\n\n"
        "Write a 3-paragraph cover letter. Include:\n"
        "1. Opening: why this role and company specifically\n"
        "2. Middle: 2-3 concrete achievements relevant to the JD\n"
        "3. Closing: call to action\n"
        "Return ONLY the cover letter text. No subject line, no date, no address."
    )
    return _chat(system, user, temperature=0.8, timeout=60)


# ─────────────────────────────────────────────────────
#  10. Skills Gap Analysis
# ─────────────────────────────────────────────────────
def skills_gap_analysis(resume_text: str, job_description: str, language: str = 'en') -> dict:
    system = (
        "You are a career coach and hiring expert. Analyze the gap between a candidate's "
        "skills and a job description. Be specific and actionable. "
        + _language_instruction(language, json_mode=True)
    )
    user = (
        f"Job Description:\n{job_description[:2000]}\n\n"
        f"Candidate CV:\n{resume_text[:3000]}\n\n"
        "Return a JSON object with:\n"
        "- match_score (0-100)\n"
        "- strong_areas (array of 4 strings: skills candidate already has that match)\n"
        "- gap_skills (array of 6 strings: skills missing from CV but required by JD)\n"
        "- quick_wins (array of 3 strings: easiest gaps to fill fast)\n"
        "- learning_resources (array of 3 strings: specific courses/certifications to get)\n"
        "- summary (string, 2 sentences)\n"
        "Return ONLY the JSON object."
    )
    result = _chat(system, user, temperature=0.3, timeout=60)
    if result['ok']:
        try:
            text  = result['content']
            start = text.find('{')
            end   = text.rfind('}') + 1
            result['gap'] = json.loads(text[start:end])
        except Exception:
            result['gap'] = {}
    return result


# ─────────────────────────────────────────────────────
#  11. Predict Interview Questions
# ─────────────────────────────────────────────────────
def predict_interview_questions(resume_text: str, job_description: str, language: str = 'en') -> dict:
    system = (
        "You are a senior interviewer and career coach. Based on a CV and job description, "
        "predict the most likely interview questions and provide strong answer tips. "
        + _language_instruction(language, json_mode=True)
    )
    user = (
        f"Job Description:\n{job_description[:1500]}\n\n"
        f"Candidate CV:\n{resume_text[:2500]}\n\n"
        "Return a JSON object with:\n"
        "- technical (array of 4 objects: {question, tip})\n"
        "- behavioral (array of 4 objects: {question, tip})\n"
        "- culture_fit (array of 2 objects: {question, tip})\n"
        "Return ONLY the JSON object."
    )
    result = _chat(system, user, temperature=0.5, timeout=60)
    if result['ok']:
        try:
            text  = result['content']
            start = text.find('{')
            end   = text.rfind('}') + 1
            result['questions'] = json.loads(text[start:end])
        except Exception:
            result['questions'] = {}
    return result


# ─────────────────────────────────────────────────────
#  12. Translate Resume Content
# ─────────────────────────────────────────────────────
def translate_resume_content(resume_json: dict, target_language: str) -> dict:
    """
    Translate all human-readable text fields in the resume dict.
    resume_json is the same structure used/returned by parse_uploaded_cv.
    """
    system = (
        f"You are a professional translator. Translate all human-readable text fields "
        f"in the provided JSON to {target_language}. "
        "Keep proper nouns (company names, product names, URLs, dates, technical terms) in their original form. "
        "Return the entire JSON object with the same structure but translated values."
    )
    user = (
        f"Translate the following resume JSON to {target_language}.\n\n"
        f"{json.dumps(resume_json, ensure_ascii=False)[:8000]}\n\n"
        "Return ONLY the translated JSON object."
    )
    result = _chat(system, user, temperature=0.2, timeout=120)
    if result['ok']:
        try:
            text  = result['content']
            start = text.find('{')
            end   = text.rfind('}') + 1
            result['translated'] = json.loads(text[start:end])
        except Exception:
            result['translated'] = {}
            result['ok'] = False
            result['error'] = 'Could not parse translated JSON.'
    return result


# ─────────────────────────────────────────────────────
#  13. LinkedIn Profile Scraper
# ─────────────────────────────────────────────────────
def scrape_linkedin_profile(url: str) -> dict:
    """
    Attempt to fetch a public LinkedIn profile page and extract text.
    Note: LinkedIn heavily restricts scraping. This works for publicly
    accessible pages when not logged in.  Falls back gracefully.
    """
    from bs4 import BeautifulSoup

    headers = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/124.0.0.0 Safari/537.36'
        ),
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    }
    try:
        resp = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        if resp.status_code == 999:
            return {'ok': False, 'text': '', 'error': 'LinkedIn blocked the request. Please export your LinkedIn PDF and use "Import CV" instead.'}
        if resp.status_code != 200:
            return {'ok': False, 'text': '', 'error': f'Could not fetch profile (HTTP {resp.status_code}). Try exporting your LinkedIn PDF and using Import CV.'}

        soup = BeautifulSoup(resp.text, 'html.parser')
        # Remove scripts and styles
        for tag in soup(['script', 'style', 'meta', 'link']):
            tag.decompose()

        # Try to extract structured sections
        text_parts = []
        for elem in soup.find_all(['h1', 'h2', 'h3', 'p', 'span', 'li']):
            t = elem.get_text(strip=True)
            if t and len(t) > 3:
                text_parts.append(t)

        raw_text = '\n'.join(dict.fromkeys(text_parts))  # deduplicate
        if len(raw_text) < 200:
            return {'ok': False, 'text': '', 'error': 'LinkedIn requires login to view this profile. Export your LinkedIn PDF and use "Import CV" instead.'}

        return {'ok': True, 'text': raw_text[:12000], 'error': None}

    except requests.Timeout:
        return {'ok': False, 'text': '', 'error': 'Request timed out.'}
    except Exception as e:
        logger.exception('LinkedIn scrape error')
        return {'ok': False, 'text': '', 'error': str(e)}
