from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from ..forms import CertificationForm, EducationForm, LanguageForm, PersonalInfoForm, ProjectForm, SkillForm, SocialLinkForm, WorkExperienceForm
from ..models import Certification, Education, Language, PersonalInfo, Project, Skill, SocialLink, WorkExperience
from .helpers import (
    _is_ajax_request,
    _owned_resume,
)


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
