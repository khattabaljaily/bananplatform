"""
Find what is weak or missing in a resume (no AI involved – free and deterministic) and attach
the questions the coach asks. Questions are fixed, bilingual and role-agnostic on purpose:
the user supplies the facts, the AI only phrases them.
"""
import re

from ..models import PersonalInfo

# Weight of each open gap in the "strength" score (100 - sum, never below 20).
WEIGHTS = {'contact': 20, 'summary': 12, 'exp_missing': 15, 'exp_no_numbers': 8, 'exp_thin': 8}
MAX_EXPERIENCE_GAPS = 4

QUESTIONS = {
    'experience': [
        {'id': 'duties', 'ar': 'ما أهم مهامك ومسؤولياتك في هذا الدور؟', 'en': 'What were your main duties and responsibilities in this role?', 'when': 'missing'},
        {'id': 'team', 'ar': 'هل أدرت فريقاً أو عملت مع جهات محددة؟ كم عدد الأشخاص أو العملاء؟', 'en': 'Did you lead a team or work with specific groups? How many people or clients?', 'when': 'any'},
        {'id': 'result', 'ar': 'ما أكبر نتيجة حققتها؟ (نسبة نمو، مبلغ، وقت وفّرته، عدد مشاريع…)', 'en': 'What is the biggest result you achieved? (growth %, amount, time saved, number of projects…)', 'when': 'any'},
        {'id': 'tools', 'ar': 'ما الأدوات أو التقنيات أو الأساليب التي استخدمتها؟', 'en': 'Which tools, technologies or methods did you use?', 'when': 'any'},
        {'id': 'recognition', 'ar': 'هل نلت تقديراً أو ترقية أو مشروعاً تفتخر به؟', 'en': 'Any recognition, promotion or project you are proud of?', 'when': 'any'},
    ],
    'summary': [
        {'id': 'years', 'ar': 'كم سنة خبرة لديك، وفي أي مجال؟', 'en': 'How many years of experience do you have, and in which field?', 'when': 'any'},
        {'id': 'strengths', 'ar': 'ما أبرز نقاط قوتك المهنية؟', 'en': 'What are your strongest professional strengths?', 'when': 'any'},
        {'id': 'goal', 'ar': 'ما الوظيفة أو الدور الذي تستهدفه؟', 'en': 'What role are you aiming for?', 'when': 'any'},
    ],
}


def _has_number(text: str) -> bool:
    return bool(re.search(r'[\d٠-٩]', text or ''))


def _questions(kind: str, lang: str, missing: bool) -> list[dict]:
    key = 'ar' if lang == 'ar' else 'en'
    return [
        {'id': q['id'], 'q': q[key]}
        for q in QUESTIONS[kind]
        if q['when'] == 'any' or (q['when'] == 'missing' and missing)
    ]


def analyze(resume, lang: str | None = None) -> list[dict]:
    """
    Return the open gaps, most valuable first. `lang` is the language the user reads the questions in (the interface
    language); it defaults to the resume's language. The written answers still become resume text in the resume's language.
    """
    lang = lang or resume.language
    gaps = []
    info = PersonalInfo.objects.filter(resume=resume).first()

    if not info or not (info.email and info.phone):
        gaps.append({'id': 'contact', 'type': 'contact', 'reason': 'contact', 'weight': WEIGHTS['contact']})

    exp_gaps = []
    for exp in resume.experiences.all():
        desc = (exp.description or '').strip()
        if not desc:
            reason = 'exp_missing'
        elif len(desc) < 80:
            reason = 'exp_thin'
        elif not _has_number(desc):
            reason = 'exp_no_numbers'
        else:
            continue
        exp_gaps.append({
            'id': f'exp:{exp.pk}', 'type': 'experience', 'item_id': exp.pk, 'reason': reason,
            'weight': WEIGHTS[reason], 'title': f'{exp.position} – {exp.company}',
            'existing': desc, 'questions': _questions('experience', lang, missing=(reason == 'exp_missing')),
        })
    # resume.experiences is newest-first, so the most recent roles get coached first
    gaps += exp_gaps[:MAX_EXPERIENCE_GAPS]

    # The summary comes last: it is written from the experience text, so it is better after those improve.
    if not info or len((info.summary or '').strip()) < 40:
        gaps.append({
            'id': 'summary', 'type': 'summary', 'reason': 'summary', 'weight': WEIGHTS['summary'],
            'existing': (info.summary if info else '') or '',
            'questions': _questions('summary', lang, missing=True),
        })
    return gaps


def strength(gaps: list[dict]) -> int:
    return max(20, 100 - sum(g['weight'] for g in gaps))
