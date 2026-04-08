"""
DeepSeek AI service for CV Builder.
All public functions return a dict: {'ok': bool, 'data': ..., 'error': str|None}
"""

import json
import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_API_URL = settings.DEEPSEEK_API_URL
_MODEL   = settings.DEEPSEEK_MODEL
_HEADERS = {
    'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
    'Content-Type': 'application/json',
}
_TIMEOUT = 30   # seconds


# ─────────────────────────────────────────────────────
#  Internal helper
# ─────────────────────────────────────────────────────
def _chat(system_prompt: str, user_prompt: str, temperature: float = 0.7, timeout: int = _TIMEOUT) -> dict:
    payload = {
        'model': _MODEL,
        'temperature': temperature,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user',   'content': user_prompt},
        ],
    }
    try:
        resp = requests.post(_API_URL, headers=_HEADERS, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        content = data['choices'][0]['message']['content'].strip()
        tokens  = data.get('usage', {}).get('total_tokens', 0)
        return {'ok': True, 'content': content, 'tokens': tokens, 'error': None}
    except requests.Timeout:
        logger.error('DeepSeek API timeout')
        return {'ok': False, 'content': '', 'tokens': 0, 'error': 'Request timed out. Please try again.'}
    except requests.HTTPError as e:
        logger.error('DeepSeek API HTTP error: %s', e)
        return {'ok': False, 'content': '', 'tokens': 0, 'error': f'API error: {e.response.status_code}'}
    except Exception as e:
        logger.exception('DeepSeek unexpected error')
        return {'ok': False, 'content': '', 'tokens': 0, 'error': str(e)}


# ─────────────────────────────────────────────────────
#  1. Generate Professional Summary
# ─────────────────────────────────────────────────────
def generate_summary(job_title: str, years_exp: str, skills: list[str], tone: str = 'professional') -> dict:
    system = (
        "You are an expert CV writer. Write concise, powerful professional summaries "
        "that pass ATS filters and impress hiring managers. "
        "Use active verbs. Keep it 3-4 sentences. No first-person pronouns (no 'I')."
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
def generate_headline(job_title: str, specialization: str = '') -> dict:
    system = "You are an expert CV writer. Generate a short, punchy professional headline (max 12 words)."
    user = (
        f"Generate a professional headline for a {job_title}"
        + (f" specializing in {specialization}" if specialization else "")
        + ".\nReturn ONLY the headline, no extra text."
    )
    return _chat(system, user, temperature=0.7)


# ─────────────────────────────────────────────────────
#  3. Generate Work Experience Description
# ─────────────────────────────────────────────────────
def generate_exp_description(position: str, company: str, responsibilities: str = '') -> dict:
    system = (
        "You are an expert CV writer. Convert job responsibilities into powerful bullet points "
        "using the STAR format (Situation, Task, Action, Result). "
        "Start each bullet with a strong action verb. Quantify impact when possible. "
        "Return 4-5 bullet points."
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
def generate_proj_description(project_name: str, role: str = '') -> dict:
    system = (
        "You are an expert CV writer. Write a concise, impactful project description "
        "for a CV. Highlight the purpose, your contribution, technologies used, and outcomes. "
        "Return 2-3 sentences."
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
def suggest_skills(job_title: str, existing_skills: list[str] = None) -> dict:
    system = (
        "You are an expert CV writer and career coach. "
        "Suggest relevant skills that employers look for in job postings."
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
def score_ats(resume_text: str, job_title: str) -> dict:
    system = (
        "You are an ATS (Applicant Tracking System) expert and professional CV reviewer. "
        "Evaluate CVs strictly and provide actionable feedback."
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
def match_jd(resume_text: str, job_description: str) -> dict:
    system = (
        "You are an expert career coach and ATS specialist. "
        "Analyze how well a CV matches a specific job description."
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
