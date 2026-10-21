"""Live preview: render the resume with the user's *unsaved* edits, without saving anything."""
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_POST

from .. import ratelimit
from ..forms import (
    CertificationForm, EducationForm, LanguageForm, PersonalInfoForm,
    ProjectForm, SkillForm, SocialLinkForm, WorkExperienceForm,
)
from ..models import (
    Certification, Education, Language, PersonalInfo, Project, ResumeTemplate,
    Skill, SocialLink, WorkExperience,
)
from .helpers import _SITE_QR_B64, _active_resume_templates, _owned_resume, _resume_render_context, with_screen_page_margins

# section -> (form class, model)
LIVE_SECTIONS = {
    'personal': (PersonalInfoForm, PersonalInfo),
    'experience': (WorkExperienceForm, WorkExperience),
    'education': (EducationForm, Education),
    'skills': (SkillForm, Skill),
    'certifications': (CertificationForm, Certification),
    'languages': (LanguageForm, Language),
    'projects': (ProjectForm, Project),
    'social': (SocialLinkForm, SocialLink),
}


def render_document_html(request, resume, template: ResumeTemplate) -> str:
    context = _resume_render_context(resume, template)
    context.update({
        'resume': resume, 'selected_template': template,
        'for_pdf': False, 'site_qr': _SITE_QR_B64,
    })
    return with_screen_page_margins(
        render_to_string(f'cv_builder/pdf_templates/{template.template_file}', context, request=request))


def preview_template_for(resume) -> ResumeTemplate | None:
    """The resume's chosen template, or the first active one."""
    if resume.template_id and resume.template.is_active:
        return resume.template
    return _active_resume_templates().first()


@login_required
@require_POST
@xframe_options_exempt
def preview_live(request, pk):
    """
    Apply the posted (unsaved) form inside a transaction, render the document, then roll back.
    The preview therefore matches exactly what saving would produce, including ordering.
    """
    resume = _owned_resume(request, pk)
    if not ratelimit.allowed(request.user, 'live', 1500):
        return ratelimit.too_many_json()
    spec = LIVE_SECTIONS.get(request.POST.get('section', ''))
    template = preview_template_for(resume)
    if not spec or not template:
        return JsonResponse({'ok': False}, status=400)
    form_class, model = spec

    with transaction.atomic():
        try:
            if model is PersonalInfo:
                instance = PersonalInfo.objects.filter(resume=resume).first() or PersonalInfo(resume=resume)
            else:
                item_id = request.POST.get('item_id')
                instance = model.objects.filter(pk=item_id, resume=resume).first() if item_id and item_id.isdigit() else None
            form = form_class(request.POST, instance=instance)  # no FILES: previews never store uploads
            if not form.is_valid():
                transaction.set_rollback(True)
                return JsonResponse({'ok': False, 'errors': list(form.errors)}, status=422)
            obj = form.save(commit=False)
            obj.resume = resume
            if instance is None and hasattr(obj, 'order'):
                obj.order = model.objects.filter(resume=resume).count()
            obj.save()
            html = render_document_html(request, resume, template)
        finally:
            transaction.set_rollback(True)  # always discard
    return HttpResponse(html)
