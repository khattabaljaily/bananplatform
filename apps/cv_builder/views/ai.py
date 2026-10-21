from django.utils import translation
from django.utils.translation import gettext
import functools
import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse

from apps.credits.usage import usage_context

from .. import services
from ..models import AILog, PersonalInfo
from .helpers import (
    _deduct_credits,
    _owned_resume,
    _refund_credits,
    _resume_text,
)


logger = logging.getLogger(__name__)


def ai_endpoint(service_key):
    """
    POST-only AI endpoint: charges credits up front and refunds them
    automatically if the view fails or reports ok=False.
    Unexpected exceptions are logged, never leaked to the client.
    `service_key` is a string, or a callable(request) -> string when the price depends on the input
    (e.g. a photo costs more than a text document).
    """
    def decorator(view):
        @functools.wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if request.method != 'POST':
                return JsonResponse({'error': gettext('POST required')}, status=405)
            service_key_ = service_key(request) if callable(service_key) else service_key
            if (cr_err := _deduct_credits(request, service_key_)):
                return cr_err
            with usage_context(request.user, service_key_) as usage:
                try:
                    response = view(request, *args, **kwargs)
                except Http404:
                    _refund_credits(request, service_key_)
                    return JsonResponse({'ok': False, 'error': gettext('Not found.')}, status=404)
                except Exception:
                    logger.exception('AI endpoint %s failed', service_key_)
                    _refund_credits(request, service_key_)
                    return JsonResponse({'ok': False, 'error': gettext('Something went wrong. Please try again.')}, status=500)
                try:
                    ok = json.loads(response.content).get('ok', False)
                except Exception:
                    ok = response.status_code < 400
                if not ok:
                    _refund_credits(request, service_key_)
                usage.attach_points(getattr(request, '_credits_charged', 0))
                return response
        return wrapper
    return decorator


# ── AI Endpoints ──────────────────────────────────────────────

@ai_endpoint('summary')
def ai_generate_summary(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.generate_summary(
        body.get('job_title', ''), body.get('years_exp', ''), body.get('skills', []),
        language=resume.language,
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_SUMMARY,
            prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


@ai_endpoint('headline')
def ai_generate_headline(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.generate_headline(
        body.get('job_title',''), body.get('specialization',''), language=resume.language
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_HEADLINE,
            prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


@ai_endpoint('exp_description')
def ai_generate_exp_desc(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.generate_exp_description(
        body.get('position',''), body.get('company',''), body.get('responsibilities',''),
        language=resume.language,
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_EXP_DESC,
            prompt=f"{body.get('position','')} @ {body.get('company','')}",
            response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


@ai_endpoint('proj_description')
def ai_generate_proj_desc(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.generate_proj_description(
        body.get('project_name', ''), body.get('role', ''), language=resume.language
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action='proj_description',
            prompt=body.get('project_name', ''),
            response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


@ai_endpoint('skill_suggestions')
def ai_suggest_skills(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.suggest_skills(
        body.get('job_title',''), body.get('existing_skills',[]), language=resume.language
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_SKILL_SUGG,
            prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'skills': result.get('skills',[]), 'error': result['error']})


@ai_endpoint('ats_score')
def ai_ats_score(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.score_ats(_resume_text(resume), resume.target_job_title, language=translation.get_language())
    if result['ok'] and result.get('ats'):
        ats = result['ats']
        resume.ats_score    = ats.get('score')
        resume.ats_feedback = ats
        resume.save(update_fields=['ats_score','ats_feedback'])
        AILog.objects.create(resume=resume, action=AILog.ACTION_ATS,
            prompt=resume.target_job_title, response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'ats': result.get('ats',{}), 'error': result['error']})


@ai_endpoint('jd_match')
def ai_jd_match(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.match_jd(_resume_text(resume), body.get('job_description',''), language=translation.get_language())
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_JD_MATCH,
            prompt=body.get('job_description','')[:500], response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'match': result.get('match',{}), 'error': result['error']})


@ai_endpoint('rewrite')
def ai_rewrite(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.rewrite_text(body.get('text',''), body.get('context',''), language=resume.language)
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_REWRITE,
            prompt=body.get('text','')[:500], response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


# ── New AI Endpoints ─────────────────────────────────────────────────────────

@ai_endpoint('cover_letter')
def ai_cover_letter(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    personal = PersonalInfo.objects.filter(resume=resume).first()
    name     = personal.full_name if personal else resume.title
    summary  = personal.summary   if personal else ''
    exp_text = '\n'.join(
        f"{e.position} at {e.company}: {e.description[:200]}"
        for e in resume.experiences.all()[:3]
    )
    skills_text = ', '.join(s.name for s in resume.skills.all()[:12])
    result = services.generate_cover_letter(
        name=name,
        position=body.get('position', resume.target_job_title),
        company=body.get('company', ''),
        summary=summary,
        exp_text=exp_text,
        skills_text=skills_text,
        job_description=body.get('job_description', ''),
        language=resume.language,
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_COVER_LETTER,
            prompt=body.get('job_description','')[:500],
            response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})


@ai_endpoint('skills_gap')
def ai_skills_gap(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.skills_gap_analysis(
        _resume_text(resume), body.get('job_description', ''), language=translation.get_language()
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_SKILLS_GAP,
            prompt=body.get('job_description','')[:500],
            response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'gap': result.get('gap', {}), 'error': result['error']})


@ai_endpoint('interview_questions')
def ai_interview_questions(request):
    body   = json.loads(request.body)
    resume = _owned_resume(request, body.get('resume_id'))
    result = services.predict_interview_questions(
        _resume_text(resume), body.get('job_description', ''), language=resume.language
    )
    if result['ok']:
        AILog.objects.create(resume=resume, action=AILog.ACTION_INTERVIEW_QS,
            prompt=body.get('job_description','')[:500],
            response=result['content'], tokens_used=result['tokens'])
    return JsonResponse({'ok': result['ok'], 'questions': result.get('questions', {}), 'error': result['error']})
