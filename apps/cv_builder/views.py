import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST
from weasyprint import HTML

from . import services
from .forms import (
    CertificationForm, EducationForm, JDMatchForm, LanguageForm,
    PersonalInfoForm, ProjectForm, ResumeCreateForm, ResumeSettingsForm,
    SkillForm, SocialLinkForm, WorkExperienceForm,
)
from .models import (
    AILog, Certification, Education, Language, PersonalInfo,
    Project, Resume, ResumeTemplate, Skill, SocialLink, WorkExperience,
)

logger = logging.getLogger(__name__)


def _owned_resume(request, pk):
    return get_object_or_404(Resume, pk=pk, user=request.user)


def _resume_text(resume):
    parts = []
    try:
        pi = resume.personal_info
        parts.append(f"Name: {pi.full_name}")
        parts.append(f"Headline: {pi.headline}")
        if pi.summary:
            parts.append(f"Summary: {pi.summary}")
    except PersonalInfo.DoesNotExist:
        pass
    parts.append("\n--- EXPERIENCE ---")
    for exp in resume.experiences.all():
        end = 'Present' if exp.is_current else str(exp.end_date)
        parts.append(f"{exp.position} at {exp.company} ({exp.start_date} - {end})")
        if exp.description:
            parts.append(exp.description)
    parts.append("\n--- EDUCATION ---")
    for edu in resume.educations.all():
        parts.append(f"{edu.degree} in {edu.field} - {edu.institution} ({edu.end_date})")
    parts.append("\n--- SKILLS ---")
    parts.append(', '.join(s.name for s in resume.skills.all()))
    parts.append("\n--- CERTIFICATIONS ---")
    for cert in resume.certifications.all():
        parts.append(f"{cert.name} - {cert.issuer} ({cert.issue_date})")
    return '\n'.join(parts)


@login_required
def dashboard(request):
    resumes = Resume.objects.filter(user=request.user).select_related('template')
    return render(request, 'cv_builder/dashboard.html', {'resumes': resumes})


@login_required
def choose_template(request):
    templates = ResumeTemplate.objects.filter(is_active=True)
    return render(request, 'cv_builder/choose_template.html', {'templates': templates})


@login_required
def create_resume(request, template_id):
    template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)
    form = ResumeCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        resume = form.save(commit=False)
        resume.user     = request.user
        resume.template = template
        resume.save()
        return redirect('cv_builder:edit_personal', pk=resume.pk)
    return render(request, 'cv_builder/create_resume.html', {'form': form, 'template': template})


@login_required
def edit_resume(request, pk):
    return redirect('cv_builder:edit_personal', pk=pk)


@login_required
def edit_personal(request, pk):
    resume   = _owned_resume(request, pk)
    instance = PersonalInfo.objects.filter(resume=resume).first()
    form     = PersonalInfoForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        pi = form.save(commit=False)
        pi.resume = resume
        pi.save()
        messages.success(request, 'Personal info saved.')
        return redirect('cv_builder:edit_personal', pk=pk)
    return render(request, 'cv_builder/editor/personal.html', {
        'resume': resume, 'form': form, 'section': 'personal'
    })


@login_required
def edit_experience(request, pk):
    resume = _owned_resume(request, pk)
    form   = WorkExperienceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        exp = form.save(commit=False)
        exp.resume = resume
        exp.order  = resume.experiences.count()
        exp.save()
        return redirect('cv_builder:edit_experience', pk=pk)
    return render(request, 'cv_builder/editor/experience.html', {
        'resume': resume, 'form': form, 'experiences': resume.experiences.all(), 'section': 'experience'
    })


@login_required
@require_POST
def delete_experience(request, pk, exp_id):
    resume = _owned_resume(request, pk)
    WorkExperience.objects.filter(pk=exp_id, resume=resume).delete()
    return redirect('cv_builder:edit_experience', pk=pk)


@login_required
def edit_education(request, pk):
    resume = _owned_resume(request, pk)
    form   = EducationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        edu = form.save(commit=False)
        edu.resume = resume
        edu.order  = resume.educations.count()
        edu.save()
        return redirect('cv_builder:edit_education', pk=pk)
    return render(request, 'cv_builder/editor/education.html', {
        'resume': resume, 'form': form, 'educations': resume.educations.all(), 'section': 'education'
    })


@login_required
@require_POST
def delete_education(request, pk, edu_id):
    resume = _owned_resume(request, pk)
    Education.objects.filter(pk=edu_id, resume=resume).delete()
    return redirect('cv_builder:edit_education', pk=pk)


@login_required
def edit_skills(request, pk):
    resume = _owned_resume(request, pk)
    form   = SkillForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        skill = form.save(commit=False)
        skill.resume = resume
        skill.order  = resume.skills.count()
        skill.save()
        return redirect('cv_builder:edit_skills', pk=pk)
    return render(request, 'cv_builder/editor/skills.html', {
        'resume': resume, 'form': form, 'skills': resume.skills.all(), 'section': 'skills'
    })


@login_required
@require_POST
def delete_skill(request, pk, skill_id):
    resume = _owned_resume(request, pk)
    Skill.objects.filter(pk=skill_id, resume=resume).delete()
    return redirect('cv_builder:edit_skills', pk=pk)


@login_required
def edit_certifications(request, pk):
    resume = _owned_resume(request, pk)
    form   = CertificationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        cert = form.save(commit=False)
        cert.resume = resume
        cert.order  = resume.certifications.count()
        cert.save()
        return redirect('cv_builder:edit_certifications', pk=pk)
    return render(request, 'cv_builder/editor/certifications.html', {
        'resume': resume, 'form': form, 'certifications': resume.certifications.all(), 'section': 'certifications'
    })


@login_required
@require_POST
def delete_certification(request, pk, cert_id):
    resume = _owned_resume(request, pk)
    Certification.objects.filter(pk=cert_id, resume=resume).delete()
    return redirect('cv_builder:edit_certifications', pk=pk)


@login_required
def edit_languages(request, pk):
    resume = _owned_resume(request, pk)
    form   = LanguageForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        lang = form.save(commit=False)
        lang.resume = resume
        lang.order  = resume.languages.count()
        lang.save()
        return redirect('cv_builder:edit_languages', pk=pk)
    return render(request, 'cv_builder/editor/languages.html', {
        'resume': resume, 'form': form, 'languages': resume.languages.all(), 'section': 'languages'
    })


@login_required
@require_POST
def delete_language(request, pk, lang_id):
    resume = _owned_resume(request, pk)
    Language.objects.filter(pk=lang_id, resume=resume).delete()
    return redirect('cv_builder:edit_languages', pk=pk)


@login_required
def edit_projects(request, pk):
    resume = _owned_resume(request, pk)
    form   = ProjectForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        proj = form.save(commit=False)
        proj.resume = resume
        proj.order  = resume.projects.count()
        proj.save()
        return redirect('cv_builder:edit_projects', pk=pk)
    return render(request, 'cv_builder/editor/projects.html', {
        'resume': resume, 'form': form, 'projects': resume.projects.all(), 'section': 'projects'
    })


@login_required
@require_POST
def delete_project(request, pk, proj_id):
    resume = _owned_resume(request, pk)
    Project.objects.filter(pk=proj_id, resume=resume).delete()
    return redirect('cv_builder:edit_projects', pk=pk)


@login_required
def edit_social(request, pk):
    resume = _owned_resume(request, pk)
    form   = SocialLinkForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        link = form.save(commit=False)
        link.resume = resume
        link.order  = resume.social_links.count()
        link.save()
        return redirect('cv_builder:edit_social', pk=pk)
    return render(request, 'cv_builder/editor/social.html', {
        'resume': resume, 'form': form, 'social_links': resume.social_links.all(), 'section': 'social'
    })


@login_required
@require_POST
def delete_social(request, pk, link_id):
    resume = _owned_resume(request, pk)
    SocialLink.objects.filter(pk=link_id, resume=resume).delete()
    return redirect('cv_builder:edit_social', pk=pk)


@login_required
def preview_resume(request, pk):
    resume  = _owned_resume(request, pk)
    jd_form = JDMatchForm()
    return render(request, 'cv_builder/preview.html', {'resume': resume, 'jd_form': jd_form})


@login_required
def export_pdf(request, pk):
    resume = _owned_resume(request, pk)
    tpl    = 'cv_builder/pdf_templates/modern.html'
    if resume.template:
        tpl = f'cv_builder/pdf_templates/{resume.template.template_file}'
    html_string = render_to_string(tpl, {'resume': resume, 'for_pdf': True}, request=request)
    pdf = HTML(string=html_string, base_url=request.build_absolute_uri('/')).write_pdf()
    filename = f"resume_{resume.slug}.pdf"
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def duplicate_resume(request, pk):
    original = _owned_resume(request, pk)
    new_resume = Resume.objects.create(
        user=request.user,
        title=f"{original.title} (Copy)",
        target_job_title=original.target_job_title,
        template=original.template,
        status=Resume.STATUS_DRAFT,
    )
    try:
        pi = original.personal_info
        PersonalInfo.objects.create(
            resume=new_resume, full_name=pi.full_name, headline=pi.headline,
            summary=pi.summary, email=pi.email, phone=pi.phone,
            location=pi.location, website=pi.website,
        )
    except PersonalInfo.DoesNotExist:
        pass
    for exp in original.experiences.all():
        WorkExperience.objects.create(
            resume=new_resume, company=exp.company, position=exp.position,
            location=exp.location, start_date=exp.start_date, end_date=exp.end_date,
            is_current=exp.is_current, description=exp.description, order=exp.order,
        )
    for edu in original.educations.all():
        Education.objects.create(
            resume=new_resume, institution=edu.institution, degree=edu.degree,
            field=edu.field, start_date=edu.start_date, end_date=edu.end_date,
            grade=edu.grade, description=edu.description, order=edu.order,
        )
    for skill in original.skills.all():
        Skill.objects.create(
            resume=new_resume, name=skill.name, category=skill.category,
            level=skill.level, order=skill.order,
        )
    return redirect('cv_builder:edit_resume', pk=new_resume.pk)


@login_required
@require_POST
def delete_resume(request, pk):
    _owned_resume(request, pk).delete()
    return redirect('cv_builder:dashboard')


@login_required
@require_POST
def toggle_public(request, pk):
    resume = _owned_resume(request, pk)
    resume.is_public = not resume.is_public
    resume.save(update_fields=['is_public'])
    return JsonResponse({'is_public': resume.is_public})


def public_resume(request, slug):
    resume = get_object_or_404(Resume, slug=slug, is_public=True)
    tpl = 'cv_builder/pdf_templates/modern.html'
    if resume.template:
        tpl = f'cv_builder/pdf_templates/{resume.template.template_file}'
    return render(request, tpl, {'resume': resume})


# ── AI Endpoints ──────────────────────────────────────────────

@login_required
def ai_generate_summary(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.generate_summary(
            body.get('job_title', ''), body.get('years_exp', ''), body.get('skills', [])
        )
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_SUMMARY,
                prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_generate_headline(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.generate_headline(body.get('job_title',''), body.get('specialization',''))
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_HEADLINE,
                prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_generate_exp_desc(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.generate_exp_description(
            body.get('position',''), body.get('company',''), body.get('responsibilities','')
        )
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_EXP_DESC,
                prompt=f"{body.get('position','')} @ {body.get('company','')}",
                response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_generate_proj_desc(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.generate_proj_description(
            body.get('project_name', ''), body.get('role', '')
        )
        if result['ok']:
            AILog.objects.create(resume=resume, action='proj_description',
                prompt=body.get('project_name', ''),
                response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_suggest_skills(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.suggest_skills(body.get('job_title',''), body.get('existing_skills',[]))
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_SKILL_SUGG,
                prompt=body.get('job_title',''), response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'skills': result.get('skills',[]), 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_ats_score(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.score_ats(_resume_text(resume), resume.target_job_title)
        if result['ok'] and result.get('ats'):
            ats = result['ats']
            resume.ats_score    = ats.get('score')
            resume.ats_feedback = ats
            resume.save(update_fields=['ats_score','ats_feedback'])
            AILog.objects.create(resume=resume, action=AILog.ACTION_ATS,
                prompt=resume.target_job_title, response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'ats': result.get('ats',{}), 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_jd_match(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.match_jd(_resume_text(resume), body.get('job_description',''))
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_JD_MATCH,
                prompt=body.get('job_description','')[:500], response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'match': result.get('match',{}), 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_rewrite(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.rewrite_text(body.get('text',''), body.get('context',''))
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_REWRITE,
                prompt=body.get('text','')[:500], response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)
