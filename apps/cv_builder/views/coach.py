"""Resume coach: asks the user for the missing facts, then writes only from their answers."""
import json
from datetime import date

from django.utils import translation
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .. import services
from ..coach import gaps as coach_gaps
from ..coach.guard import filter_unsupported
from ..models import AILog, PersonalInfo
from .ai import ai_endpoint
from .helpers import _owned_resume

MAX_ANSWERS = 8
MAX_ANSWER_CHARS = 600


def _clean_answers(raw) -> list[dict]:
    out = []
    for item in (raw if isinstance(raw, list) else [])[:MAX_ANSWERS]:
        if not isinstance(item, dict):
            continue
        q, a = str(item.get('q') or '').strip()[:300], str(item.get('a') or '').strip()[:MAX_ANSWER_CHARS]
        if q and a:
            out.append({'q': q, 'a': a})
    return out


def _years_text(start, end) -> str:
    return f'{start.year if start else ""} {end.year if end else ""}'


def _experience_years(resume) -> int | None:
    starts = [e.start_date for e in resume.experiences.all() if e.start_date]
    return max(0, date.today().year - min(starts).year) if starts else None


def _summary_facts(resume) -> str:
    info = PersonalInfo.objects.filter(resume=resume).first()
    lines = []
    if info:
        lines += [f'Name: {info.full_name}', f'Headline: {info.headline}', f'Current summary: {info.summary}']
    if resume.target_job_title:
        lines.append(f'Target role: {resume.target_job_title}')
    for e in resume.experiences.all()[:5]:
        lines.append(f'Job: {e.position} at {e.company} ({_years_text(e.start_date, e.end_date)}). {e.description[:200]}')
    for e in resume.educations.all()[:3]:
        lines.append(f'Education: {e.degree} {e.field}, {e.institution}')
    skills = ', '.join(s.name for s in resume.skills.all()[:15])
    if skills:
        lines.append(f'Skills: {skills}')
    years = _experience_years(resume)
    if years:
        lines.append(f'Years since first job (computed from dates): {years}')
    return '\n'.join(lines)


def _payload(resume):
    gaps = coach_gaps.analyze(resume, translation.get_language())
    return {'gaps': gaps, 'strength': coach_gaps.strength(gaps)}


@login_required
def coach(request, pk):
    resume = _owned_resume(request, pk)
    return render(request, 'cv_builder/coach.html', {
        'resume': resume,
        'coach': _payload(resume),
        'draft_url': reverse('cv_builder:coach_draft', args=[pk]),
        'apply_url': reverse('cv_builder:coach_apply', args=[pk]),
        'next_url': reverse('cv_builder:preview_resume', args=[pk]),
        'personal_url': reverse('cv_builder:edit_personal', args=[pk]),
    })


@ai_endpoint('coach_polish')
def coach_draft(request, pk):
    """Write a suggestion from the user's answers. Nothing is saved here."""
    resume = _owned_resume(request, pk)
    body = json.loads(request.body)
    gap_id = str(body.get('gap_id') or '')
    answers = _clean_answers(body.get('answers'))
    if not answers:
        return JsonResponse({'ok': False, 'error': _('Answer at least one question first.')}, status=400)
    answer_text = '\n'.join(a['a'] for a in answers)

    if gap_id.startswith('exp:'):
        exp = resume.experiences.filter(pk=gap_id[4:] if gap_id[4:].isdigit() else 0).first()
        if not exp:
            return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)
        facts = f'{exp.description}\n{answer_text}\n{_years_text(exp.start_date, exp.end_date)}'
        result = services.polish_experience(exp.position, exp.company, exp.description, answers, resume.language)
        if not result['ok']:
            return JsonResponse({'ok': False, 'error': result.get('error')})
        kept, dropped = filter_unsupported(result['bullets'], facts)
        text = '\n'.join(f'• {b}' for b in kept)
        action_prompt = f'{exp.position} @ {exp.company}'
    elif gap_id == 'summary':
        facts = f'{_summary_facts(resume)}\n{answer_text}'
        result = services.write_summary_from_facts(_summary_facts(resume), answers, resume.language)
        if not result['ok']:
            return JsonResponse({'ok': False, 'error': result.get('error')})
        kept, dropped = filter_unsupported([result['text']], facts)
        text = kept[0] if kept else ''
        action_prompt = 'summary'
    else:
        return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)

    if not text:
        return JsonResponse({'ok': False, 'error': _(
            'We could not write this from your answers without adding details you did not give. '
            'Please add more specifics (numbers, names, tools) and try again.')})
    AILog.objects.create(resume=resume, action='coach', prompt=action_prompt, response=text, tokens_used=result['tokens'])
    return JsonResponse({'ok': True, 'text': text, 'dropped': len(dropped)})


@login_required
@require_POST
def coach_apply(request, pk):
    """Save the (possibly edited) suggestion the user accepted."""
    resume = _owned_resume(request, pk)
    try:
        body = json.loads(request.body)
        gap_id, text = str(body['gap_id']), str(body['text']).strip()
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    if not text or len(text) > 5000:
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)

    if gap_id.startswith('exp:'):
        exp = resume.experiences.filter(pk=gap_id[4:] if gap_id[4:].isdigit() else 0).first()
        if not exp:
            return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)
        exp.description = text
        exp.save(update_fields=['description'])
    elif gap_id == 'summary':
        info = PersonalInfo.objects.filter(resume=resume).first()
        if not info:
            return JsonResponse({'ok': False, 'error': _('Add your personal details first.')}, status=400)
        info.summary = text
        info.save(update_fields=['summary'])
    else:
        return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)
    return JsonResponse({'ok': True, 'message': _('Saved.'), 'data': _payload(resume)})
