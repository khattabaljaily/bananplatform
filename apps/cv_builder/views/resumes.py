import json
import logging
import mimetypes
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import get_language, gettext as _
from django.views.decorators.http import require_POST
from apps.credits.utils import credit_message
from apps.credits.charging import InsufficientCredits, charged

from .. import services
from ..forms import ResumeCreateForm
from ..intake import extract as intake_extract
from ..models import (
    AILog, Certification, Education, Language, PersonalInfo, Project, Resume, ResumeTemplate,
    Skill, SocialLink, SourceDocument, WorkExperience,
)
from .helpers import (
    _active_resume_templates,
    _is_ajax_request,
    _owned_resume,
    _resume_render_context,
)


logger = logging.getLogger(__name__)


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
    """
    "Import CV" button: reads a PDF/Word file and sends the user to the review screen of the smart start
    (nothing is created until they confirm; dates are never invented). Photos and scans go through Smart Start.
    """
    uploaded = request.FILES.get('cv_file')
    if not uploaded:
        messages.error(request, _('No file uploaded.'))
        return redirect('cv_builder:dashboard')
    err = intake_extract.validate_upload(uploaded.name, uploaded.size)
    if err:
        messages.error(request, _(err))
        return redirect('cv_builder:dashboard')

    name, raw = uploaded.name[:255], uploaded.read()
    kind = intake_extract.kind_of(name)
    if kind == 'docx':
        res = intake_extract.extract_text(name, raw)
        text = res.get('text', '')
    elif kind == 'pdf':
        text = intake_extract.pdf_text_layer(raw)
    else:
        text = ''
    if len(text) < intake_extract.MIN_TEXT_LAYER_CHARS:
        messages.info(request, _('This file is a photo or a scan. Use Smart Start, which reads photos with AI.'))
        return redirect('cv_builder:start')

    batch = uuid.uuid4()
    try:
        with charged(request.user, 'intake_doc') as ch:
            result = services.extract_document(text[:intake_extract.MAX_TEXT_CHARS], name)
            if result['ok']:
                doc = SourceDocument(
                    user=request.user, batch=batch, original_name=name, mime_type=uploaded.content_type or '',
                    size=len(raw), doc_type=result['doc_type'], status=SourceDocument.STATUS_EXTRACTED,
                    extracted_text=text[:intake_extract.MAX_TEXT_CHARS], extracted_data=result['data'],
                )
                doc.file.save(name, ContentFile(raw), save=False)
                doc.save()
                ch.success()
    except InsufficientCredits as exc:
        messages.error(request, credit_message(exc.code, exc.cost, exc.balance))
        return redirect('cv_builder:dashboard')
    if not result['ok']:
        messages.error(request, _('AI parsing failed: %(error)s') % {'error': result.get('error') or _('Unknown error')})
        return redirect('cv_builder:dashboard')
    return redirect('cv_builder:intake_review', batch=batch)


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


def _photo_response(resume):
    personal = PersonalInfo.objects.filter(resume=resume).only('photo').first()
    if not personal or not personal.photo or not personal.photo.storage.exists(personal.photo.name):
        raise Http404
    mime = mimetypes.guess_type(personal.photo.name)[0] or 'image/jpeg'
    response = FileResponse(personal.photo.open('rb'), content_type=mime)
    response['Cache-Control'] = 'private, max-age=3600'
    return response


@login_required
def resume_photo(request, pk):
    """The resume photo, for its owner (media files are not served publicly)."""
    return _photo_response(_owned_resume(request, pk))


def public_resume_photo(request, slug):
    """The photo of a resume its owner made public."""
    return _photo_response(get_object_or_404(Resume, slug=slug, is_public=True))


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

    try:
        with charged(request.user, 'translate_resume') as ch:
            result = services.translate_resume_content(resume_json, lang_display)
            if result['ok']:
                ch.success()
    except InsufficientCredits as exc:
        messages.error(request, credit_message(exc.code, exc.cost, exc.balance))
        return redirect('cv_builder:preview_resume', pk=pk)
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
    """Import from a public LinkedIn profile URL: read it, then review before anything is created."""
    url = request.POST.get('linkedin_url', '').strip()
    if not url:
        messages.error(request, _('Please provide a LinkedIn profile URL.'))
        return redirect('cv_builder:dashboard')

    scrape_result = services.scrape_linkedin_profile(url)        # no AI involved, nothing charged
    if not scrape_result['ok']:
        messages.error(request, scrape_result['error'])
        return redirect('cv_builder:dashboard')

    batch = uuid.uuid4()
    text = scrape_result['text'][:intake_extract.MAX_TEXT_CHARS]
    try:
        with charged(request.user, 'intake_doc') as ch:
            result = services.extract_document(text, 'linkedin-profile')
            if result['ok']:
                SourceDocument.objects.create(
                    user=request.user, batch=batch, original_name='LinkedIn', size=len(text),
                    doc_type=SourceDocument.TYPE_LINKEDIN, status=SourceDocument.STATUS_EXTRACTED,
                    extracted_text=text, extracted_data=result['data'],
                )
                ch.success()
    except InsufficientCredits as exc:
        messages.error(request, credit_message(exc.code, exc.cost, exc.balance))
        return redirect('cv_builder:dashboard')
    if not result['ok']:
        messages.error(request, _('Could not parse LinkedIn profile: %(error)s') % {'error': result.get('error')})
        return redirect('cv_builder:dashboard')
    return redirect('cv_builder:intake_review', batch=batch)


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
