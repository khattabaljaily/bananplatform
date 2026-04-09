import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.messages import get_messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_exempt

from apps.cv_builder.models import Resume, ResumeTemplate
from apps.cv_builder.views import _SITE_QR_B64, _active_resume_templates, _resume_render_context


def home(request):
	# Consume any queued messages so home never shows stale alerts.
	for _ in get_messages(request):
		pass
	return render(request, 'core/home.html')


@login_required
def admin_dashboard(request):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access the control dashboard.')
		return redirect('core:home')

	resumes = Resume.objects.select_related('user', 'template').order_by('-updated_at', '-id')

	status_rows = list(
		resumes.values('status').annotate(count=Count('id')).order_by('status')
	)
	language_rows = list(
		resumes.values('language').annotate(count=Count('id')).order_by('language')
	)

	status_labels = {
		Resume.STATUS_DRAFT: 'Draft',
		Resume.STATUS_COMPLETE: 'Complete',
		Resume.STATUS_ARCHIVED: 'Archived',
	}
	language_labels = {
		Resume.LANG_EN: 'English',
		Resume.LANG_AR: 'Arabic',
	}

	context = {
		'total_resumes': resumes.count(),
		'total_users': Resume.objects.values('user_id').distinct().count(),
		'public_count': resumes.filter(is_public=True).count(),
		'status_chart_labels_json': json.dumps([status_labels.get(r['status'], r['status']) for r in status_rows]),
		'status_chart_data_json': json.dumps([r['count'] for r in status_rows]),
		'language_chart_labels_json': json.dumps([language_labels.get(r['language'], r['language']) for r in language_rows]),
		'language_chart_data_json': json.dumps([r['count'] for r in language_rows]),
	}
	return render(request, 'core/admin_dashboard.html', context)


@login_required
def admin_cv_builder(request):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access the control dashboard.')
		return redirect('core:home')

	resumes = Resume.objects.select_related('user', 'template').order_by('-updated_at', '-id')
	templates = _active_resume_templates()
	default_template = templates.first()

	context = {
		'resumes': resumes,
		'templates': templates,
		'default_template': default_template,
		'total_resumes': resumes.count(),
	}
	return render(request, 'core/admin_cv_builder.html', context)


@login_required
def admin_preview_resume(request, pk, template_id=None):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access this preview.')
		return redirect('core:home')

	resume = get_object_or_404(Resume.objects.select_related('user', 'template'), pk=pk)
	templates = _active_resume_templates()

	if template_id is not None:
		selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)
	else:
		selected_template = resume.template if resume.template and resume.template.is_active else templates.first()
		if selected_template is None:
			messages.error(request, 'No active templates available.')
			return redirect('core:admin_dashboard')

	preview_document_url = reverse(
		'core:admin_preview_resume_document',
		kwargs={'pk': resume.pk, 'template_id': selected_template.pk},
	)

	return render(request, 'core/admin_preview.html', {
		'resume': resume,
		'templates': templates,
		'selected_template': selected_template,
		'preview_document_url': preview_document_url,
	})


@login_required
@xframe_options_exempt
def admin_preview_resume_document(request, pk, template_id):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access this preview.')
		return redirect('core:home')

	resume = get_object_or_404(Resume.objects.select_related('user', 'template'), pk=pk)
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
