import json
import io
import base64
import logging
import mimetypes
import os
from urllib.parse import urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import get_language, override as translation_override
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_exempt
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


# ── Credits helper ────────────────────────────────────────────────────────────

def _deduct_credits(request, service_key: str):
    """
    Check balance and deduct credits for an AI service call.
    Returns None on success (or if user is exempt / in free period).
    Returns a 402 JsonResponse if the user cannot afford the cost.
    """
    try:
        from apps.credits.utils import check_and_deduct
        r = check_and_deduct(request.user, service_key)
        if not r['ok']:
            return JsonResponse({
                'ok': False,
                'error_code': 'insufficient_credits',
                'cost': r['cost'],
                'balance': r['balance'],
            }, status=402)
        return None
    except Exception:
        # If credits system is unavailable, allow the call to proceed
        return None



def _build_site_qr_b64():
    try:
        import qrcode
        buf = io.BytesIO()
        qrcode.make('https://enjazplatform.com').save(buf, format='PNG')
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ''

_SITE_QR_B64 = _build_site_qr_b64()


DEFAULT_TEMPLATE_DEFINITIONS = [
    {
        'name': 'Modern',
        'slug': 'modern',
        'description': 'A clean, modern resume with a strong hierarchy and ATS-friendly layout.',
        'template_file': 'modern.html',
        'is_active': True,
        'order': 1,
    },
    {
        'name': 'Executive',
        'slug': 'executive',
        'description': 'A polished executive layout with a structured side panel and ATS-friendly content flow.',
        'template_file': 'executive.html',
        'is_active': True,
        'order': 2,
    },
    {
        'name': 'Classic',
        'slug': 'classic',
        'description': 'Traditional layout with photo, narrow section-label column on the left, and progress-bar skills.',
        'template_file': 'classic.html',
        'is_active': True,
        'order': 3,
    },
    {
        'name': 'Clean',
        'slug': 'clean',
        'description': 'Bordered header box, bulleted list sections, and progress-bar skills. Crisp and minimal.',
        'template_file': 'clean.html',
        'is_active': True,
        'order': 4,
    },
    {
        'name': 'Sidebar',
        'slug': 'sidebar',
        'description': 'Photo float with definition-list layout: section labels on the left, content on the right.',
        'template_file': 'sidebar.html',
        'is_active': True,
        'order': 5,
    },
    {
        'name': 'Timeline',
        'slug': 'timeline',
        'description': 'Centered header with single-column timeline design and star-rated languages.',
        'template_file': 'timeline.html',
        'is_active': True,
        'order': 6,
    },
]


def _owned_resume(request, pk):
    return get_object_or_404(Resume, pk=pk, user=request.user)


def _is_ajax_request(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _ensure_default_resume_templates():
    created_templates = []
    for template_data in DEFAULT_TEMPLATE_DEFINITIONS:
        template, _ = ResumeTemplate.objects.get_or_create(
            slug=template_data['slug'],
            defaults={k: v for k, v in template_data.items() if k != 'slug'},
        )
        changed = False
        for field, value in template_data.items():
            if getattr(template, field) != value:
                setattr(template, field, value)
                changed = True
        if changed:
            template.save()
        created_templates.append(template)
    return created_templates


def _active_resume_templates():
    _ensure_default_resume_templates()
    return ResumeTemplate.objects.filter(is_active=True).order_by('order', 'pk')


def _resume_render_context(resume, selected_template=None):
    return {
        'resume': resume,
        'template': selected_template or resume.template,
        'personal': PersonalInfo.objects.filter(resume=resume).first(),
        'experiences': resume.experiences.all().order_by('-end_date'),
        'educations': resume.educations.all().order_by('-end_date'),
        'skills': resume.skills.all(),
        'certifications': resume.certifications.all().order_by('-issue_date'),
        'languages': resume.languages.all(),
        'projects': resume.projects.all().order_by('-end_date'),
        'social_links': resume.social_links.all(),
    }


def _resume_photo_src_for_pdf(resume):
    personal = PersonalInfo.objects.filter(resume=resume).only('photo').first()
    if not personal or not personal.photo:
        return ''

    try:
        photo_path = personal.photo.path
        with open(photo_path, 'rb') as f:
            content = f.read()
        mime, _ = mimetypes.guess_type(photo_path)
        mime = mime or 'image/jpeg'
        encoded = base64.b64encode(content).decode('ascii')
        return f'data:{mime};base64,{encoded}'
    except Exception:
        try:
            return personal.photo.url
        except Exception:
            return ''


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
    resumes = Resume.objects.filter(user=request.user).select_related('template').order_by('created_at', 'pk')
    return render(request, 'cv_builder/dashboard.html', {'resumes': resumes})


@login_required
def choose_template(request, pk):
    resume = _owned_resume(request, pk)
    templates = _active_resume_templates()
    context = _resume_render_context(resume, templates.first())
    context.update({
        'resume': resume,
        'templates': templates,
    })
    return render(request, 'cv_builder/choose_template.html', context)


@login_required
def create_resume(request, template_id=None):
    template = None
    if template_id is not None:
        template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    current_lang = (get_language() or '').lower()
    selected_language = Resume.LANG_AR if current_lang.startswith('ar') else Resume.LANG_EN

    if request.method == 'POST':
        # Enforce language from active UI locale; ignore client-side language changes.
        post_data = request.POST.copy()
        post_data['language'] = selected_language
        form = ResumeCreateForm(post_data)
    else:
        form = ResumeCreateForm(initial={'language': selected_language})

    if request.method == 'POST' and form.is_valid():
        resume = form.save(commit=False)
        resume.user = request.user
        resume.template = template
        resume.language = selected_language
        resume.save()
        return redirect('cv_builder:edit_personal', pk=resume.pk)
    return render(request, 'cv_builder/create_resume.html', {'form': form, 'template': template})


@login_required
@require_POST
def upload_cv(request):
    """Accept a PDF or DOCX file, parse it with AI, and create a fully populated resume."""
    # Credits check
    from apps.credits.utils import check_and_deduct
    cr = check_and_deduct(request.user, 'upload_cv')
    if not cr['ok']:
        messages.error(request, _('Insufficient credits. This service costs %(cost)s pts (you have %(bal)s pts).') % {'cost': cr['cost'], 'bal': cr['balance']})
        return redirect('cv_builder:dashboard')
    uploaded = request.FILES.get('cv_file')
    if not uploaded:
        messages.error(request, _('No file uploaded.'))
        return redirect('cv_builder:dashboard')

    ext = uploaded.name.rsplit('.', 1)[-1].lower()
    if ext not in ('pdf', 'doc', 'docx'):
        messages.error(request, _('Only PDF and Word (.doc/.docx) files are accepted.'))
        return redirect('cv_builder:dashboard')

    # ── Extract raw text ──────────────────────────────────────
    raw_text = ''
    try:
        if ext == 'pdf':
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(uploaded.read()))
            raw_text = '\n'.join(
                page.extract_text() or '' for page in reader.pages
            )
        else:  # docx / doc
            import docx
            doc = docx.Document(io.BytesIO(uploaded.read()))
            raw_text = '\n'.join(p.text for p in doc.paragraphs)
    except Exception as e:
        logger.error('CV file extraction error: %s', e)
        messages.error(request, _('Could not read the file. Make sure it is a valid PDF or Word document.'))
        return redirect('cv_builder:dashboard')

    if not raw_text.strip():
        messages.error(request, _('The uploaded file appears to be empty or image-only (scanned PDF). Please use a text-based PDF or Word file.'))
        return redirect('cv_builder:dashboard')

    # ── Call AI parser ────────────────────────────────────────
    result = services.parse_uploaded_cv(raw_text)
    if not result['ok']:
        messages.error(request, _('AI parsing failed: %(error)s') % {'error': result.get('error', _('Unknown error'))})
        return redirect('cv_builder:dashboard')

    data = result['data']

    # ── Helper: safe date parse ───────────────────────────────
    from datetime import date
    def _date(val):
        if not val or val in ('null', 'None', ''):
            return None
        try:
            from datetime import datetime
            return datetime.strptime(str(val)[:10], '%Y-%m-%d').date()
        except Exception:
            return None

    # ── Create Resume ─────────────────────────────────────────
    title = (data.get('title') or uploaded.name.rsplit('.', 1)[0])[:120]
    resume = Resume.objects.create(
        user=request.user,
        title=title,
        target_job_title=(data.get('target_job_title') or '')[:120],
    )

    # Personal info
    p = data.get('personal') or {}
    if any(p.values()):
        PersonalInfo.objects.create(
            resume=resume,
            full_name=(p.get('full_name') or '')[:120],
            headline=(p.get('headline') or '')[:160],
            summary=p.get('summary') or '',
            email=(p.get('email') or '')[:254],
            phone=(p.get('phone') or '')[:30],
            location=(p.get('location') or '')[:120],
            website=(p.get('website') or '')[:200],
        )

    # Experiences
    for i, exp in enumerate(data.get('experiences') or []):
        sd = _date(exp.get('start_date')) or date(2020, 1, 1)
        WorkExperience.objects.create(
            resume=resume,
            company=(exp.get('company') or '')[:120],
            position=(exp.get('position') or '')[:120],
            location=(exp.get('location') or '')[:100],
            start_date=sd,
            end_date=_date(exp.get('end_date')),
            is_current=bool(exp.get('is_current', False)),
            description=exp.get('description') or '',
            order=i,
        )

    # Educations
    for i, edu in enumerate(data.get('educations') or []):
        sd = _date(edu.get('start_date')) or date(2015, 1, 1)
        Education.objects.create(
            resume=resume,
            institution=(edu.get('institution') or '')[:150],
            degree=(edu.get('degree') or '')[:100],
            field=(edu.get('field') or '')[:100],
            start_date=sd,
            end_date=_date(edu.get('end_date')),
            grade=(edu.get('grade') or '')[:30],
            description=edu.get('description') or '',
            order=i,
        )

    # Skills
    valid_cats = {'technical', 'soft', 'other'}
    for i, sk in enumerate(data.get('skills') or []):
        cat = sk.get('category', 'technical')
        if cat not in valid_cats:
            cat = 'technical'
        level = sk.get('level', 3)
        try:
            level = max(1, min(5, int(level)))
        except Exception:
            level = 3
        Skill.objects.create(
            resume=resume,
            name=(sk.get('name') or '')[:80],
            category=cat,
            level=level,
            order=i,
        )

    # Languages
    valid_levels = {'basic', 'conversational', 'professional', 'native'}
    for i, lang in enumerate(data.get('languages') or []):
        lvl = lang.get('level', 'professional')
        if lvl not in valid_levels:
            lvl = 'professional'
        Language.objects.create(
            resume=resume,
            name=(lang.get('name') or '')[:60],
            level=lvl,
            order=i,
        )

    # Certifications
    for i, cert in enumerate(data.get('certifications') or []):
        issue = _date(cert.get('issue_date')) or date(2020, 1, 1)
        Certification.objects.create(
            resume=resume,
            name=(cert.get('name') or '')[:150],
            issuer=(cert.get('issuer') or '')[:120],
            issue_date=issue,
            expiry_date=_date(cert.get('expiry_date')),
            credential_url=(cert.get('credential_url') or '')[:200],
            order=i,
        )

    # Projects
    for i, proj in enumerate(data.get('projects') or []):
        Project.objects.create(
            resume=resume,
            name=(proj.get('name') or '')[:120],
            role=(proj.get('role') or '')[:100],
            url=(proj.get('url') or '')[:200],
            start_date=_date(proj.get('start_date')),
            end_date=_date(proj.get('end_date')),
            description=proj.get('description') or '',
            order=i,
        )

    # Social links
    valid_platforms = {'linkedin', 'github', 'twitter', 'portfolio', 'behance', 'dribbble', 'other'}
    for i, link in enumerate(data.get('social_links') or []):
        plat = link.get('platform', 'other')
        if plat not in valid_platforms:
            plat = 'other'
        url = (link.get('url') or '').strip()
        if url:
            SocialLink.objects.create(
                resume=resume,
                platform=plat,
                url=url[:200],
                order=i,
            )

    messages.success(request, _('"%(title)s" imported successfully! Review and choose a template.') % {'title': resume.title})
    return redirect('cv_builder:choose_template', pk=resume.pk)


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
        messages.success(request, _('Personal info saved.'))
        return redirect('cv_builder:edit_personal', pk=pk)
    return render(request, 'cv_builder/editor/personal.html', {
        'resume': resume, 'form': form, 'section': 'personal'
    })


@login_required
def edit_experience(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = WorkExperience.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = WorkExperience.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = WorkExperienceForm(request.POST, instance=instance)
        if form.is_valid():
            exp = form.save(commit=False)
            exp.resume = resume
            if not instance:
                exp.order = resume.experiences.count()
            exp.save()
            messages.success(request, _('Experience updated.') if instance else _('Experience added.'))
            return redirect('cv_builder:edit_experience', pk=pk)
        editing = instance
    else:
        form = WorkExperienceForm(instance=editing)

    return render(request, 'cv_builder/editor/experience.html', {
        'resume': resume,
        'form': form,
        'experiences': resume.experiences.all(),
        'editing': editing,
        'section': 'experience',
    })


@login_required
@require_POST
def delete_experience(request, pk, exp_id):
    resume = _owned_resume(request, pk)
    WorkExperience.objects.filter(pk=exp_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Experience deleted.'})
    return redirect('cv_builder:edit_experience', pk=pk)


@login_required
def edit_education(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = Education.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = Education.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = EducationForm(request.POST, instance=instance)
        if form.is_valid():
            edu = form.save(commit=False)
            edu.resume = resume
            if not instance:
                edu.order = resume.educations.count()
            edu.save()
            messages.success(request, _('Education updated.') if instance else _('Education added.'))
            return redirect('cv_builder:edit_education', pk=pk)
        editing = instance
    else:
        form = EducationForm(instance=editing)

    return render(request, 'cv_builder/editor/education.html', {
        'resume': resume,
        'form': form,
        'educations': resume.educations.all(),
        'editing': editing,
        'section': 'education',
    })


@login_required
@require_POST
def delete_education(request, pk, edu_id):
    resume = _owned_resume(request, pk)
    Education.objects.filter(pk=edu_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Education deleted.'})
    return redirect('cv_builder:edit_education', pk=pk)


@login_required
def edit_skills(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = Skill.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = Skill.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = SkillForm(request.POST, instance=instance)
        if form.is_valid():
            skill = form.save(commit=False)
            skill.resume = resume
            if not instance:
                skill.order = resume.skills.count()
            skill.save()
            messages.success(request, _('Skill updated.') if instance else _('Skill added.'))
            return redirect('cv_builder:edit_skills', pk=pk)
        editing = instance
    else:
        form = SkillForm(instance=editing)

    return render(request, 'cv_builder/editor/skills.html', {
        'resume': resume,
        'form': form,
        'skills': resume.skills.all(),
        'editing': editing,
        'section': 'skills',
    })


@login_required
@require_POST
def delete_skill(request, pk, skill_id):
    resume = _owned_resume(request, pk)
    Skill.objects.filter(pk=skill_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Skill deleted.'})
    return redirect('cv_builder:edit_skills', pk=pk)


@login_required
def edit_certifications(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = Certification.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = Certification.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = CertificationForm(request.POST, instance=instance)
        if form.is_valid():
            cert = form.save(commit=False)
            cert.resume = resume
            if not instance:
                cert.order = resume.certifications.count()
            cert.save()
            messages.success(request, _('Certification updated.') if instance else _('Certification added.'))
            return redirect('cv_builder:edit_certifications', pk=pk)
        editing = instance
    else:
        form = CertificationForm(instance=editing)

    return render(request, 'cv_builder/editor/certifications.html', {
        'resume': resume,
        'form': form,
        'certifications': resume.certifications.all(),
        'editing': editing,
        'section': 'certifications',
    })


@login_required
@require_POST
def delete_certification(request, pk, cert_id):
    resume = _owned_resume(request, pk)
    Certification.objects.filter(pk=cert_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Certification deleted.'})
    return redirect('cv_builder:edit_certifications', pk=pk)


@login_required
def edit_languages(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = Language.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = Language.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = LanguageForm(request.POST, instance=instance)
        if form.is_valid():
            lang = form.save(commit=False)
            lang.resume = resume
            if not instance:
                lang.order = resume.languages.count()
            lang.save()
            messages.success(request, _('Language updated.') if instance else _('Language added.'))
            return redirect('cv_builder:edit_languages', pk=pk)
        editing = instance
    else:
        form = LanguageForm(instance=editing)

    return render(request, 'cv_builder/editor/languages.html', {
        'resume': resume,
        'form': form,
        'languages': resume.languages.all(),
        'editing': editing,
        'section': 'languages',
    })


@login_required
@require_POST
def delete_language(request, pk, lang_id):
    resume = _owned_resume(request, pk)
    Language.objects.filter(pk=lang_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Language deleted.'})
    return redirect('cv_builder:edit_languages', pk=pk)


@login_required
def edit_projects(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = Project.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = Project.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = ProjectForm(request.POST, instance=instance)
        if form.is_valid():
            proj = form.save(commit=False)
            proj.resume = resume
            if not instance:
                proj.order = resume.projects.count()
            proj.save()
            messages.success(request, _('Project updated.') if instance else _('Project added.'))
            return redirect('cv_builder:edit_projects', pk=pk)
        editing = instance
    else:
        form = ProjectForm(instance=editing)

    return render(request, 'cv_builder/editor/projects.html', {
        'resume': resume,
        'form': form,
        'projects': resume.projects.all(),
        'editing': editing,
        'section': 'projects',
    })


@login_required
@require_POST
def delete_project(request, pk, proj_id):
    resume = _owned_resume(request, pk)
    Project.objects.filter(pk=proj_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Project deleted.'})
    return redirect('cv_builder:edit_projects', pk=pk)


@login_required
def edit_social(request, pk):
    resume = _owned_resume(request, pk)
    editing = None
    if request.GET.get('edit'):
        editing = SocialLink.objects.filter(pk=request.GET.get('edit'), resume=resume).first()

    if request.method == 'POST':
        item_id = request.POST.get('item_id')
        instance = SocialLink.objects.filter(pk=item_id, resume=resume).first() if item_id else None
        form = SocialLinkForm(request.POST, instance=instance)
        if form.is_valid():
            link = form.save(commit=False)
            link.resume = resume
            if not instance:
                link.order = resume.social_links.count()
            link.save()
            messages.success(request, _('Social link updated.') if instance else _('Social link added.'))
            return redirect('cv_builder:edit_social', pk=pk)
        editing = instance
    else:
        form = SocialLinkForm(instance=editing)

    return render(request, 'cv_builder/editor/social.html', {
        'resume': resume,
        'form': form,
        'social_links': resume.social_links.all(),
        'editing': editing,
        'section': 'social',
    })


@login_required
@require_POST
def delete_social(request, pk, link_id):
    resume = _owned_resume(request, pk)
    SocialLink.objects.filter(pk=link_id, resume=resume).delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': 'Social link deleted.'})
    return redirect('cv_builder:edit_social', pk=pk)


@login_required
def preview_resume(request, pk, template_id=None):
    resume = _owned_resume(request, pk)

    # /cv/<pk>/preview/ with no template → pick one first.
    if template_id is None:
        messages.info(request, _('Choose a template to preview your resume.'))
        return redirect('cv_builder:choose_template', pk=pk)

    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    preview_document_url = reverse(
        'cv_builder:preview_resume_document',
        kwargs={'pk': resume.pk, 'template_id': selected_template.pk},
    )
    export_pdf_url = reverse(
        'cv_builder:export_pdf_with_template',
        kwargs={'pk': resume.pk, 'template_id': selected_template.pk},
    )

    context = _resume_render_context(resume, selected_template)
    context.update({
        'resume': resume,
        'selected_template': selected_template,
        'for_pdf': False,
        'preview_document_url': preview_document_url,
        'export_pdf_url': export_pdf_url,
    })
    return render(request, 'cv_builder/preview.html', context)




@login_required
@xframe_options_exempt
def preview_resume_document(request, pk, template_id):
    resume = _owned_resume(request, pk)
    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    context = _resume_render_context(resume, selected_template)
    context.update({
        'resume': resume,
        'selected_template': selected_template,
        'for_pdf': False,
        'site_qr': _SITE_QR_B64,
    })

    tpl = f'cv_builder/pdf_templates/{selected_template.template_file}'
    return render(request, tpl, context)


@login_required
def export_pdf(request, pk, template_id=None):
    resume = _owned_resume(request, pk)
    if template_id is None:
        messages.info(request, _('Please choose a template before download.'))
        return redirect('cv_builder:choose_template', pk=pk)
    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    tpl = 'cv_builder/pdf_templates/modern.html'
    if selected_template:
        tpl = f'cv_builder/pdf_templates/{selected_template.template_file}'

    context = _resume_render_context(resume, selected_template)
    context['for_pdf'] = True
    context['site_qr'] = _SITE_QR_B64
    context['personal_photo_src'] = _resume_photo_src_for_pdf(resume)
    context['font_dir'] = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo')
    pdf_lang = resume.language if resume.language else 'en'
    with translation_override(pdf_lang):
        html_string = render_to_string(tpl, context, request=request)

    # Custom fetcher: resolve /static/... directly from filesystem (no HTTP round-trip)
    # This ensures fonts load reliably in both dev and production environments.
    from weasyprint.urls import default_url_fetcher
    from django.contrib.staticfiles import finders

    def _url_fetcher(url):
        parsed = urlparse(url)
        path = (parsed.path or '').lstrip('/')

        if not path:
            return default_url_fetcher(url)

        static_url = (settings.STATIC_URL or '/static/').lstrip('/')
        if path.startswith(static_url):
            rel = path[len(static_url):]
            found = finders.find(rel)
            if found:
                with open(found, 'rb') as f:
                    data = f.read()
                mime = 'application/octet-stream'
                if found.endswith('.ttf'):
                    mime = 'font/truetype'
                elif found.endswith('.woff2'):
                    mime = 'font/woff2'
                elif found.endswith('.png'):
                    mime = 'image/png'
                elif found.endswith('.jpg') or found.endswith('.jpeg'):
                    mime = 'image/jpeg'
                return {'content': data, 'mime_type': mime}

        media_url = (settings.MEDIA_URL or '/media/').lstrip('/')
        if path.startswith(media_url):
            rel = path[len(media_url):].lstrip('/')
            media_root = os.path.normpath(str(settings.MEDIA_ROOT))
            media_file = os.path.normpath(os.path.join(media_root, rel))
            if media_file.startswith(media_root) and os.path.exists(media_file):
                with open(media_file, 'rb') as f:
                    data = f.read()
                mime, _ = mimetypes.guess_type(media_file)
                return {'content': data, 'mime_type': mime or 'application/octet-stream'}

        marker = f"/{media_url}"
        if marker in f"/{path}":
            rel = f"/{path}".split(marker, 1)[1].lstrip('/')
            media_root = os.path.normpath(str(settings.MEDIA_ROOT))
            media_file = os.path.normpath(os.path.join(media_root, rel))
            if media_file.startswith(media_root) and os.path.exists(media_file):
                with open(media_file, 'rb') as f:
                    data = f.read()
                mime, _ = mimetypes.guess_type(media_file)
                return {'content': data, 'mime_type': mime or 'application/octet-stream'}

        return default_url_fetcher(url)

    pdf = HTML(
        string=html_string,
        base_url=request.build_absolute_uri('/'),
        url_fetcher=_url_fetcher,
    ).write_pdf()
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
        language=original.language,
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
    for cert in original.certifications.all():
        Certification.objects.create(
            resume=new_resume,
            name=cert.name,
            issuer=cert.issuer,
            issue_date=cert.issue_date,
            expiry_date=cert.expiry_date,
            credential_url=cert.credential_url,
            order=cert.order,
        )
    for lang in original.languages.all():
        Language.objects.create(
            resume=new_resume,
            name=lang.name,
            level=lang.level,
            order=lang.order,
        )
    for proj in original.projects.all():
        Project.objects.create(
            resume=new_resume,
            name=proj.name,
            role=proj.role,
            url=proj.url,
            start_date=proj.start_date,
            end_date=proj.end_date,
            description=proj.description,
            order=proj.order,
        )
    for social in original.social_links.all():
        SocialLink.objects.create(
            resume=new_resume,
            platform=social.platform,
            url=social.url,
            order=social.order,
        )
    if _is_ajax_request(request):
        return JsonResponse({
            'ok': True,
            'message': _('"%(title)s" duplicated.') % {'title': new_resume.title},
            'resume': {
                'id': new_resume.pk,
                'title': new_resume.title,
                'target_job_title': new_resume.target_job_title or '',
                'status': new_resume.status,
                'status_display': new_resume.get_status_display(),
                'ats_score': new_resume.ats_score,
                'template_name': new_resume.template.translated_name if new_resume.template else _('Default template'),
                'is_public': new_resume.is_public,
                'updated_at': date_format(new_resume.updated_at, 'M j, Y'),
                'urls': {
                    'edit': reverse('cv_builder:edit_resume', kwargs={'pk': new_resume.pk}),
                    'preview': reverse('cv_builder:preview_resume', kwargs={'pk': new_resume.pk}),
                    'choose_template': reverse('cv_builder:choose_template', kwargs={'pk': new_resume.pk}),
                    'duplicate': reverse('cv_builder:duplicate_resume', kwargs={'pk': new_resume.pk}),
                    'delete': reverse('cv_builder:delete_resume', kwargs={'pk': new_resume.pk}),
                }
            }
        })
    return redirect('cv_builder:edit_resume', pk=new_resume.pk)


@login_required
@require_POST
def delete_resume(request, pk):
    resume = _owned_resume(request, pk)
    title = resume.title
    resume.delete()
    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': _('"%(title)s" deleted.') % {'title': title}})
    return redirect('cv_builder:dashboard')


@login_required
@require_POST
def rename_resume(request, pk):
    resume = _owned_resume(request, pk)
    title = (request.POST.get('title') or '').strip()
    if not title:
        if _is_ajax_request(request):
            return JsonResponse({'ok': False, 'error': _('Title is required.')}, status=400)
        messages.error(request, _('Title is required.'))
        return redirect('cv_builder:dashboard')

    resume.title = title
    resume.save(update_fields=['title', 'updated_at'])

    if _is_ajax_request(request):
        return JsonResponse({'ok': True, 'message': _('CV renamed successfully.'), 'title': resume.title})
    messages.success(request, _('CV renamed successfully.'))
    return redirect('cv_builder:dashboard')


@login_required
@require_POST
def toggle_public(request, pk):
    resume = _owned_resume(request, pk)
    resume.is_public = not resume.is_public
    resume.save(update_fields=['is_public'])
    if not _is_ajax_request(request):
        return redirect('cv_builder:preview_resume', pk=pk)
    return JsonResponse({'is_public': resume.is_public})


def public_resume(request, slug):
    resume = get_object_or_404(Resume, slug=slug, is_public=True)
    return render(request, 'cv_builder/public_resume.html', _resume_render_context(resume, resume.template))


# ── AI Endpoints ──────────────────────────────────────────────

@login_required
def ai_generate_summary(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'summary')): return cr_err
    try:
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
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_generate_headline(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'headline')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.generate_headline(
            body.get('job_title',''), body.get('specialization',''), language=resume.language
        )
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
    if (cr_err := _deduct_credits(request, 'exp_description')): return cr_err
    try:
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
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_generate_proj_desc(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'proj_description')): return cr_err
    try:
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
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_suggest_skills(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'skill_suggestions')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.suggest_skills(
            body.get('job_title',''), body.get('existing_skills',[]), language=resume.language
        )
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
    if (cr_err := _deduct_credits(request, 'ats_score')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.score_ats(_resume_text(resume), resume.target_job_title, language=resume.language)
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
    if (cr_err := _deduct_credits(request, 'jd_match')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.match_jd(_resume_text(resume), body.get('job_description',''), language=resume.language)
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
    if (cr_err := _deduct_credits(request, 'rewrite')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.rewrite_text(body.get('text',''), body.get('context',''), language=resume.language)
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_REWRITE,
                prompt=body.get('text','')[:500], response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'text': result['content'], 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


# ── New AI Endpoints ─────────────────────────────────────────────────────────

@login_required
def ai_cover_letter(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'cover_letter')): return cr_err
    try:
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
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_skills_gap(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'skills_gap')): return cr_err
    try:
        body   = json.loads(request.body)
        resume = _owned_resume(request, body.get('resume_id'))
        result = services.skills_gap_analysis(
            _resume_text(resume), body.get('job_description', ''), language=resume.language
        )
        if result['ok']:
            AILog.objects.create(resume=resume, action=AILog.ACTION_SKILLS_GAP,
                prompt=body.get('job_description','')[:500],
                response=result['content'], tokens_used=result['tokens'])
        return JsonResponse({'ok': result['ok'], 'gap': result.get('gap', {}), 'error': result['error']})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
def ai_interview_questions(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    if (cr_err := _deduct_credits(request, 'interview_questions')): return cr_err
    try:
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
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def reorder_sections(request, pk):
    resume = _owned_resume(request, pk)
    try:
        body  = json.loads(request.body)
        order = body.get('order', [])
        if isinstance(order, list):
            resume.section_order = order
            resume.save(update_fields=['section_order'])
        return JsonResponse({'ok': True})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def translate_resume(request, pk):
    """Create a translated copy of the resume using AI."""
    resume  = _owned_resume(request, pk)
    lang    = request.POST.get('language', '').strip()  # 'ar' or 'en'
    if lang not in ('ar', 'en'):
        messages.error(request, _('Please select a target language.'))
        return redirect('cv_builder:preview_resume', pk=pk)
    # Credits check
    from apps.credits.utils import check_and_deduct
    cr = check_and_deduct(request.user, 'translate')
    if not cr['ok']:
        messages.error(request, _('Insufficient credits. This service costs %(cost)s pts (you have %(bal)s pts).') % {'cost': cr['cost'], 'bal': cr['balance']})
        return redirect('cv_builder:preview_resume', pk=pk)
    lang_display = 'Arabic' if lang == 'ar' else 'English'

    # Build resume_json from current data
    personal = PersonalInfo.objects.filter(resume=resume).first()
    resume_json = {
        'title':           f"{resume.title} ({lang_display})",
        'target_job_title': resume.target_job_title,
        'personal': {
            'full_name': personal.full_name  if personal else '',
            'headline':  personal.headline   if personal else '',
            'summary':   personal.summary    if personal else '',
            'email':     personal.email      if personal else '',
            'phone':     personal.phone      if personal else '',
            'location':  personal.location   if personal else '',
            'website':   personal.website    if personal else '',
        } if personal else {},
        'experiences': [
            {'company': e.company, 'position': e.position, 'location': e.location,
             'description': e.description, 'is_current': e.is_current,
             'start_date': str(e.start_date), 'end_date': str(e.end_date) if e.end_date else None}
            for e in resume.experiences.all()
        ],
        'educations': [
            {'institution': e.institution, 'degree': e.degree, 'field': e.field,
             'grade': e.grade, 'description': e.description,
             'start_date': str(e.start_date), 'end_date': str(e.end_date) if e.end_date else None}
            for e in resume.educations.all()
        ],
        'skills': [{'name': s.name, 'category': s.category, 'level': s.level} for s in resume.skills.all()],
        'languages': [{'name': l.name, 'level': l.level} for l in resume.languages.all()],
        'certifications': [
            {'name': c.name, 'issuer': c.issuer, 'issue_date': str(c.issue_date),
             'expiry_date': str(c.expiry_date) if c.expiry_date else None, 'credential_url': c.credential_url}
            for c in resume.certifications.all()
        ],
        'projects': [
            {'name': p.name, 'role': p.role, 'url': p.url, 'description': p.description,
             'start_date': str(p.start_date) if p.start_date else None,
             'end_date': str(p.end_date) if p.end_date else None}
            for p in resume.projects.all()
        ],
        'social_links': [{'platform': l.platform, 'url': l.url} for l in resume.social_links.all()],
    }

    result = services.translate_resume_content(resume_json, lang_display)
    if not result['ok']:
        messages.error(request, _('Translation failed: %(error)s') % {'error': result['error']})
        return redirect('cv_builder:preview_resume', pk=pk)

    translated = result['translated']
    AILog.objects.create(resume=resume, action=AILog.ACTION_TRANSLATE,
        prompt=lang_display, response=result['content'][:1000], tokens_used=result['tokens'])

    # Create new resume from translated data, set language field automatically
    new_pk = _create_resume_from_data(request.user, translated, template=resume.template, language=lang)
    messages.success(request, _('Translated resume (%(lang)s) created successfully.') % {'lang': lang_display})
    return redirect('cv_builder:edit_resume', pk=new_pk)


def _create_resume_from_data(user, data, template=None, language=None):
    """Create a full Resume from a parsed data dict. Returns new resume pk."""
    import datetime

    def _parse_date(val):
        if not val:
            return None
        try:
            return datetime.date.fromisoformat(str(val)[:10])
        except Exception:
            return None

    create_kwargs = dict(
        user=user,
        title=data.get('title', 'Untitled'),
        target_job_title=data.get('target_job_title', ''),
        template=template,
        status=Resume.STATUS_DRAFT,
    )
    if language in (Resume.LANG_EN, Resume.LANG_AR):
        create_kwargs['language'] = language
    new_resume = Resume.objects.create(**create_kwargs)
    p = data.get('personal', {})
    if p:
        PersonalInfo.objects.create(
            resume=new_resume,
            full_name=p.get('full_name', ''),
            headline=p.get('headline', ''),
            summary=p.get('summary', ''),
            email=p.get('email', ''),
            phone=p.get('phone', ''),
            location=p.get('location', ''),
            website=p.get('website', ''),
        )
    for i, exp in enumerate(data.get('experiences', [])):
        sd = _parse_date(exp.get('start_date'))
        if not sd:
            continue
        WorkExperience.objects.create(
            resume=new_resume,
            company=exp.get('company', ''), position=exp.get('position', ''),
            location=exp.get('location', ''), start_date=sd,
            end_date=_parse_date(exp.get('end_date')),
            is_current=exp.get('is_current', False),
            description=exp.get('description', ''), order=i,
        )
    for i, edu in enumerate(data.get('educations', [])):
        sd = _parse_date(edu.get('start_date'))
        if not sd:
            continue
        Education.objects.create(
            resume=new_resume,
            institution=edu.get('institution', ''), degree=edu.get('degree', ''),
            field=edu.get('field', ''), start_date=sd,
            end_date=_parse_date(edu.get('end_date')),
            grade=edu.get('grade', ''), description=edu.get('description', ''), order=i,
        )
    for i, skill in enumerate(data.get('skills', [])):
        cat = skill.get('category', 'technical')
        if cat not in ('technical', 'soft', 'other'):
            cat = 'other'
        Skill.objects.create(
            resume=new_resume, name=skill.get('name', ''),
            category=cat, level=min(max(int(skill.get('level', 3)), 1), 5), order=i,
        )
    for i, lang in enumerate(data.get('languages', [])):
        lvl = lang.get('level', 'professional')
        if lvl not in ('basic', 'conversational', 'professional', 'native'):
            lvl = 'professional'
        Language.objects.create(resume=new_resume, name=lang.get('name', ''), level=lvl, order=i)
    for i, cert in enumerate(data.get('certifications', [])):
        sd = _parse_date(cert.get('issue_date'))
        if not sd:
            continue
        Certification.objects.create(
            resume=new_resume, name=cert.get('name', ''), issuer=cert.get('issuer', ''),
            issue_date=sd, expiry_date=_parse_date(cert.get('expiry_date')),
            credential_url=cert.get('credential_url', ''), order=i,
        )
    for i, proj in enumerate(data.get('projects', [])):
        Project.objects.create(
            resume=new_resume, name=proj.get('name', ''), role=proj.get('role', ''),
            url=proj.get('url', ''), description=proj.get('description', ''),
            start_date=_parse_date(proj.get('start_date')),
            end_date=_parse_date(proj.get('end_date')), order=i,
        )
    for i, link in enumerate(data.get('social_links', [])):
        plat = link.get('platform', 'other')
        if plat not in dict(SocialLink.PLATFORM_CHOICES):
            plat = 'other'
        SocialLink.objects.create(resume=new_resume, platform=plat, url=link.get('url', ''), order=i)
    return new_resume.pk


@login_required
@require_POST
def import_linkedin(request):
    """Import CV from a public LinkedIn profile URL."""
    url = request.POST.get('linkedin_url', '').strip()
    if not url:
        messages.error(request, _('Please provide a LinkedIn profile URL.'))
        return redirect('cv_builder:dashboard')

    # Fetch page text
    scrape_result = services.scrape_linkedin_profile(url)
    if not scrape_result['ok']:
        messages.error(request, scrape_result['error'])
        return redirect('cv_builder:dashboard')

    # Parse with AI (same as uploaded CV)
    parse_result = services.parse_uploaded_cv(scrape_result['text'])
    if not parse_result['ok']:
        messages.error(request, _('Could not parse LinkedIn profile: %(error)s') % {'error': parse_result['error']})
        return redirect('cv_builder:dashboard')

    new_pk = _create_resume_from_data(request.user, parse_result['data'])
    messages.success(request, _('LinkedIn profile imported successfully! Review and complete your resume.'))
    return redirect('cv_builder:choose_template', pk=new_pk)


def public_resume_qr(request, slug):
    """Return a QR code PNG for the public resume URL."""
    import qrcode
    from io import BytesIO

    resume = get_object_or_404(Resume, slug=slug, is_public=True)
    public_url = request.build_absolute_uri(
        reverse('cv_builder:public_resume', kwargs={'slug': slug})
    )
    img = qrcode.make(public_url)
    buf = BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return HttpResponse(buf.read(), content_type='image/png')
