import json
from collections import defaultdict
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.messages import get_messages
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext as _, override
from django.views.decorators.clickjacking import xframe_options_exempt

from apps.accounts.models import AuditLog
from apps.car_comparator.models import CarComparison
from apps.comparator.models import Comparison
from apps.contracts.models import Contract
from apps.credits.models import PointsTransaction, ServiceCost, UserCredits
from apps.cv_analyzer.models import CvAnalysis
from apps.cv_builder.models import Resume, ResumeTemplate
from apps.cv_builder.views import _SITE_QR_B64, _active_resume_templates, _resume_render_context
from apps.ocr_tools.models import OCRJob
from apps.pdf_cleaner.models import PDFCleanerJob
from apps.summarizer.models import Summary
from apps.translator.models import Translation

User = get_user_model()


def _safe_reverse(route_name):
	try:
		return reverse(route_name)
	except NoReverseMatch:
		return '#'


def _safe_reverse_with_kwargs(route_name, **kwargs):
	try:
		return reverse(route_name, kwargs=kwargs)
	except NoReverseMatch:
		return '#'


def _admin_forbidden(request):
	messages.error(request, 'Only superusers can access the control dashboard.')
	return redirect('core:home')


def _render_admin_dashboard_page(request, template_name):
	with override('en'):
		return render(request, template_name, _build_admin_dashboard_context())


def _build_admin_dashboard_context():
	now = timezone.now()
	week_cutoff = now - timedelta(days=6)
	month_cutoff = now - timedelta(days=30)

	resumes = Resume.objects.select_related('user', 'template').order_by('-updated_at', '-id')
	default_resume_template = _active_resume_templates().first()
	contracts = Contract.objects.select_related('user').order_by('-updated_at', '-id')
	translations = Translation.objects.select_related('user').order_by('-created_at')
	summaries = Summary.objects.select_related('user').order_by('-created_at')
	device_comparisons = Comparison.objects.select_related('user').order_by('-created_at')
	car_comparisons = CarComparison.objects.select_related('user').order_by('-created_at')
	cv_analyses = CvAnalysis.objects.select_related('user').order_by('-created_at')
	ocr_jobs = OCRJob.objects.select_related('user').order_by('-created_at')
	pdf_jobs = PDFCleanerJob.objects.select_related('user').order_by('-created_at')

	status_labels = {
		Resume.STATUS_DRAFT: _('Draft'),
		Resume.STATUS_COMPLETE: _('Complete'),
		Resume.STATUS_ARCHIVED: _('Archived'),
	}
	language_labels = {
		Resume.LANG_EN: _('English'),
		Resume.LANG_AR: _('Arabic'),
	}

	status_rows = list(resumes.values('status').annotate(count=Count('id')).order_by('status'))
	language_rows = list(resumes.values('language').annotate(count=Count('id')).order_by('language'))

	app_operations = [
		{
			'key': 'cv_builder',
			'name': _('CV Builder'),
			'description': _('Resume creation, templates, and AI writing assistance.'),
			'icon': 'fa-file-lines',
			'total': resumes.count(),
			'pending': resumes.filter(status=Resume.STATUS_DRAFT).count(),
			'failed': 0,
			'url': _safe_reverse_with_kwargs('core:admin_apps_center_records', app_key='cv_builder'),
			'history_url': _safe_reverse_with_kwargs('core:admin_apps_center_records', app_key='cv_builder'),
		},
		{
			'key': 'contracts',
			'name': _('Contracts'),
			'description': _('Contract drafting, generation, and export workflows.'),
			'icon': 'fa-file-signature',
			'total': contracts.count(),
			'pending': contracts.filter(status=Contract.STATUS_DRAFT).count(),
			'failed': 0,
			'url': _safe_reverse('contracts:dashboard'),
			'history_url': _safe_reverse('contracts:dashboard'),
		},
		{
			'key': 'translator',
			'name': _('Translator'),
			'description': _('AI document translation between Arabic and English.'),
			'icon': 'fa-language',
			'total': translations.count(),
			'pending': translations.filter(status=Translation.STATUS_PENDING).count(),
			'failed': translations.filter(status=Translation.STATUS_FAILED).count(),
			'url': _safe_reverse('translator:translate'),
			'history_url': _safe_reverse('translator:history'),
		},
		{
			'key': 'summarizer',
			'name': _('Summarizer'),
			'description': _('Text/document summarization with configurable output length.'),
			'icon': 'fa-align-left',
			'total': summaries.count(),
			'pending': summaries.filter(status=Summary.STATUS_PENDING).count(),
			'failed': summaries.filter(status=Summary.STATUS_FAILED).count(),
			'url': _safe_reverse('summarizer:summarize'),
			'history_url': _safe_reverse('summarizer:history'),
		},
		{
			'key': 'device_comparator',
			'name': _('Device Comparator'),
			'description': _('Compare phones and devices with AI-generated analysis.'),
			'icon': 'fa-mobile-screen-button',
			'total': device_comparisons.count(),
			'pending': device_comparisons.filter(status=Comparison.STATUS_PENDING).count(),
			'failed': device_comparisons.filter(status=Comparison.STATUS_FAILED).count(),
			'url': _safe_reverse('comparator:compare'),
			'history_url': _safe_reverse('comparator:history'),
		},
		{
			'key': 'car_comparator',
			'name': _('Car Comparator'),
			'description': _('Compare cars and generate structured recommendation outputs.'),
			'icon': 'fa-car-side',
			'total': car_comparisons.count(),
			'pending': car_comparisons.filter(status=CarComparison.STATUS_PENDING).count(),
			'failed': car_comparisons.filter(status=CarComparison.STATUS_FAILED).count(),
			'url': _safe_reverse('car_comparator:compare'),
			'history_url': _safe_reverse('car_comparator:history'),
		},
		{
			'key': 'cv_analyzer',
			'name': _('CV Analyzer'),
			'description': _('Analyze CV quality and receive optimization suggestions.'),
			'icon': 'fa-magnifying-glass-chart',
			'total': cv_analyses.count(),
			'pending': cv_analyses.filter(status=CvAnalysis.STATUS_PENDING).count(),
			'failed': cv_analyses.filter(status=CvAnalysis.STATUS_FAILED).count(),
			'url': _safe_reverse('cv_analyzer:analyze'),
			'history_url': _safe_reverse('cv_analyzer:history'),
		},
		{
			'key': 'ocr_tools',
			'name': _('OCR Tools'),
			'description': _('Extract editable text from files with OCR pipeline.'),
			'icon': 'fa-file-waveform',
			'total': ocr_jobs.count(),
			'pending': ocr_jobs.filter(status=OCRJob.STATUS_PENDING).count(),
			'failed': ocr_jobs.filter(status=OCRJob.STATUS_FAILED).count(),
			'url': _safe_reverse('ocr_tools:extract'),
			'history_url': _safe_reverse('ocr_tools:history'),
		},
		{
			'key': 'pdf_cleaner',
			'name': _('PDF Cleaner'),
			'description': _('Clean PDF output and convert to editable documents.'),
			'icon': 'fa-file-word',
			'total': pdf_jobs.count(),
			'pending': pdf_jobs.filter(status=PDFCleanerJob.STATUS_PENDING).count(),
			'failed': pdf_jobs.filter(status=PDFCleanerJob.STATUS_FAILED).count(),
			'url': _safe_reverse('pdf_cleaner:clean'),
			'history_url': _safe_reverse('pdf_cleaner:history'),
		},
	]

	processing_app_keys = {
		'translator',
		'summarizer',
		'device_comparator',
		'car_comparator',
		'cv_analyzer',
		'ocr_tools',
		'pdf_cleaner',
	}
	processing_operations = [item for item in app_operations if item['key'] in processing_app_keys]
	draft_resumes_count = resumes.filter(status=Resume.STATUS_DRAFT).count()
	processing_total_operations = sum(item['total'] for item in processing_operations)
	processing_pending_jobs = sum(item['pending'] for item in processing_operations)
	processing_failed_jobs = sum(item['failed'] for item in processing_operations)

	total_operations = sum(item['total'] for item in app_operations)
	pending_jobs = sum(item['pending'] for item in app_operations)
	failed_jobs = sum(item['failed'] for item in app_operations)

	app_operations_labels = [item['name'] for item in app_operations]
	app_operations_data = [item['total'] for item in app_operations]

	daily_map = {(week_cutoff.date() + timedelta(days=offset)): 0 for offset in range(7)}
	for model in [Contract, Translation, Summary, Comparison, CarComparison, CvAnalysis, OCRJob, PDFCleanerJob]:
		for row in model.objects.filter(created_at__date__gte=week_cutoff.date()).annotate(day=TruncDate('created_at')).values('day').annotate(total=Count('id')):
			daily_map[row['day']] = daily_map.get(row['day'], 0) + row['total']
	daily_labels = [day.strftime('%b %d') for day in daily_map.keys()]
	daily_data = list(daily_map.values())

	users_daily_map = {(week_cutoff.date() + timedelta(days=offset)): 0 for offset in range(7)}
	for row in User.objects.filter(date_joined__date__gte=week_cutoff.date()).annotate(day=TruncDate('date_joined')).values('day').annotate(total=Count('id')):
		users_daily_map[row['day']] = row['total']
	new_users_daily_data = list(users_daily_map.values())

	top_service_rows = list(
		PointsTransaction.objects.exclude(service_key='')
		.values('service_key')
		.annotate(total=Count('id'))
		.order_by('-total')[:6]
	)
	service_name_map = {
		obj.service_key: obj.service_name
		for obj in ServiceCost.objects.filter(service_key__in=[row['service_key'] for row in top_service_rows])
	}
	top_service_labels = [service_name_map.get(row['service_key'], row['service_key'].replace('_', ' ').title()) for row in top_service_rows]
	top_service_data = [row['total'] for row in top_service_rows]

	recent_activity = []

	def add_activity(rows, app_label, item_builder, tool_route):
		for row in rows[:3]:
			recent_activity.append({
				'app': app_label,
				'user': getattr(getattr(row, 'user', None), 'username', '-'),
				'item': item_builder(row),
				'time': getattr(row, 'updated_at', None) or getattr(row, 'created_at', None) or getattr(row, 'timestamp', None),
				'url': _safe_reverse(tool_route),
			})

	add_activity(resumes, _('CV Builder'), lambda row: row.title, 'core:admin_apps_center')
	add_activity(contracts, _('Contracts'), lambda row: row.title, 'contracts:dashboard')
	add_activity(translations, _('Translator'), lambda row: row.original_filename, 'translator:history')
	add_activity(summaries, _('Summarizer'), lambda row: row.original_filename, 'summarizer:history')
	add_activity(device_comparisons, _('Device Comparator'), lambda row: f'{row.device_a} vs {row.device_b}', 'comparator:history')
	add_activity(car_comparisons, _('Car Comparator'), lambda row: f'{row.car_a} vs {row.car_b}', 'car_comparator:history')
	add_activity(cv_analyses, _('CV Analyzer'), lambda row: row.original_filename, 'cv_analyzer:history')
	add_activity(ocr_jobs, _('OCR Tools'), lambda row: str(getattr(row.input_file, 'name', _('File'))).split('/')[-1], 'ocr_tools:history')
	add_activity(pdf_jobs, _('PDF Cleaner'), lambda row: str(getattr(row.input_file, 'name', _('File'))).split('/')[-1], 'pdf_cleaner:history')

	for log in AuditLog.objects.select_related('user').all()[:6]:
		recent_activity.append({
			'app': _('Accounts'),
			'user': getattr(getattr(log, 'user', None), 'username', '-'),
			'item': log.get_action_display(),
			'time': log.timestamp,
			'url': _safe_reverse('accounts:admin_audit_logs'),
		})

	recent_activity = sorted(recent_activity, key=lambda item: item['time'] or now, reverse=True)
	recent_activity = recent_activity[:18]

	app_center_items = []
	app_center_items_by_app = {}

	def build_app_center_rows(rows, app_label, item_builder, action_builder=None):
		items = []
		for row in rows:
			timestamp = getattr(row, 'created_at', None) or getattr(row, 'updated_at', None) or getattr(row, 'timestamp', None)
			status_attr = getattr(row, 'get_status_display', None)
			if callable(status_attr):
				status_value = status_attr()
			else:
				status_value = getattr(row, 'status', '-')
			user_obj = getattr(row, 'user', None)
			item = {
				'app': app_label,
				'user': getattr(user_obj, 'username', '-'),
				'email': getattr(user_obj, 'email', ''),
				'item': item_builder(row),
				'time': timestamp,
				'status': status_value,
			}
			if action_builder:
				item.update(action_builder(row))
			items.append(item)
		return items

	def cv_builder_actions(row):
		return {
			'action_url': _safe_reverse_with_kwargs('core:admin_preview_resume', pk=row.pk),
			'action_label': _('Preview'),
			'cv_language': row.get_language_display(),
		}

	def _result_actions(namespace, row):
		return {
			'action_url': _safe_reverse_with_kwargs(f'{namespace}:result', pk=row.pk),
			'action_label': _('View Result'),
		}

	app_center_items_by_app['cv_builder'] = build_app_center_rows(resumes, _('CV Builder'), lambda row: row.title, cv_builder_actions)
	app_center_items_by_app['contracts'] = build_app_center_rows(contracts, _('Contracts'), lambda row: row.title, lambda row: {'action_url': _safe_reverse_with_kwargs('contracts:preview', pk=row.pk), 'action_label': _('Preview')})
	app_center_items_by_app['translator'] = build_app_center_rows(translations, _('Translator'), lambda row: row.original_filename, lambda row: _result_actions('translator', row))
	app_center_items_by_app['summarizer'] = build_app_center_rows(summaries, _('Summarizer'), lambda row: row.original_filename, lambda row: _result_actions('summarizer', row))
	app_center_items_by_app['device_comparator'] = build_app_center_rows(device_comparisons, _('Device Comparator'), lambda row: f'{row.device_a} vs {row.device_b}', lambda row: _result_actions('comparator', row))
	app_center_items_by_app['car_comparator'] = build_app_center_rows(car_comparisons, _('Car Comparator'), lambda row: f'{row.car_a} vs {row.car_b}', lambda row: _result_actions('car_comparator', row))
	app_center_items_by_app['cv_analyzer'] = build_app_center_rows(cv_analyses, _('CV Analyzer'), lambda row: row.original_filename, lambda row: _result_actions('cv_analyzer', row))
	app_center_items_by_app['ocr_tools'] = build_app_center_rows(ocr_jobs, _('OCR Tools'), lambda row: str(getattr(row.input_file, 'name', _('File'))).split('/')[-1], lambda row: _result_actions('ocr_tools', row))
	app_center_items_by_app['pdf_cleaner'] = build_app_center_rows(pdf_jobs, _('PDF Cleaner'), lambda row: str(getattr(row.input_file, 'name', _('File'))).split('/')[-1], lambda row: _result_actions('pdf_cleaner', row))

	for items in app_center_items_by_app.values():
		app_center_items.extend(items)

	app_center_items = sorted(app_center_items, key=lambda item: item['time'] or now, reverse=True)
	for key, items in app_center_items_by_app.items():
		app_center_items_by_app[key] = sorted(items, key=lambda item: item['time'] or now, reverse=True)

	points_spent_30d = abs(
		PointsTransaction.objects.filter(delta__lt=0, created_at__gte=month_cutoff).aggregate(total=Sum('delta'))['total'] or 0
	)

	quick_controls = [
		{'title': _('Manage CV Records'), 'icon': 'fa-file-lines', 'url': _safe_reverse_with_kwargs('core:admin_apps_center_records', app_key='cv_builder')},
		{'title': _('Manage Users & Balances'), 'icon': 'fa-users-gear', 'url': _safe_reverse('credits:admin_credits')},
		{'title': _('Open Django Admin'), 'icon': 'fa-screwdriver-wrench', 'url': _safe_reverse('admin:index')},
	]

	admin_shortcuts = [
		{'title': _('Overview'), 'icon': 'fa-chart-line', 'url': _safe_reverse('core:admin_dashboard')},
		{'title': _('Apps Center'), 'icon': 'fa-layer-group', 'url': _safe_reverse('core:admin_apps_center')},
		{'title': _('Activity Center'), 'icon': 'fa-timeline', 'url': _safe_reverse('core:admin_activity_center')},
		{'title': _('System Health'), 'icon': 'fa-heart-pulse', 'url': _safe_reverse('core:admin_system_center')},
		{'title': _('Insights'), 'icon': 'fa-chart-pie', 'url': _safe_reverse('core:admin_insights_center')},
	]

	user_action_map = defaultdict(int)
	for queryset in [resumes, contracts, translations, summaries, device_comparisons, car_comparisons, cv_analyses, ocr_jobs, pdf_jobs]:
		for row in queryset.values('user__username').annotate(total=Count('id')).order_by('-total')[:10]:
			if row['user__username']:
				user_action_map[row['user__username']] += row['total']
	top_active_users = sorted(
		[{'username': username, 'total': total} for username, total in user_action_map.items()],
		key=lambda item: item['total'],
		reverse=True,
	)[:8]

	recent_errors = []
	for row in translations.filter(status=Translation.STATUS_FAILED)[:3]:
		recent_errors.append({'app': _('Translator'), 'user': row.user.username, 'item': row.original_filename, 'time': row.created_at})
	for row in summaries.filter(status=Summary.STATUS_FAILED)[:3]:
		recent_errors.append({'app': _('Summarizer'), 'user': row.user.username, 'item': row.original_filename, 'time': row.created_at})
	for row in cv_analyses.filter(status=CvAnalysis.STATUS_FAILED)[:3]:
		recent_errors.append({'app': _('CV Analyzer'), 'user': row.user.username, 'item': row.original_filename, 'time': row.created_at})
	for row in ocr_jobs.filter(status=OCRJob.STATUS_FAILED)[:3]:
		recent_errors.append({'app': _('OCR Tools'), 'user': row.user.username, 'item': row.error_message[:100] if row.error_message else _('Failed OCR job'), 'time': row.created_at})
	for row in pdf_jobs.filter(status=PDFCleanerJob.STATUS_FAILED)[:3]:
		recent_errors.append({'app': _('PDF Cleaner'), 'user': row.user.username, 'item': row.error_message[:100] if row.error_message else _('Failed PDF cleaning job'), 'time': row.created_at})
	recent_errors = sorted(recent_errors, key=lambda item: item['time'], reverse=True)[:10]

	health_checks = [
		{'label': _('Total users'), 'value': User.objects.count(), 'status': 'ok'},
		{'label': _('Inactive users'), 'value': User.objects.filter(is_active=False).count(), 'status': 'warn'},
		{'label': _('Superusers'), 'value': User.objects.filter(is_superuser=True).count(), 'status': 'ok'},
		{'label': _('Failed jobs (7d)'), 'value': sum([
			translations.filter(status=Translation.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			summaries.filter(status=Summary.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			device_comparisons.filter(status=Comparison.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			car_comparisons.filter(status=CarComparison.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			cv_analyses.filter(status=CvAnalysis.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			ocr_jobs.filter(status=OCRJob.STATUS_FAILED, created_at__gte=week_cutoff).count(),
			pdf_jobs.filter(status=PDFCleanerJob.STATUS_FAILED, created_at__gte=week_cutoff).count(),
		]), 'status': 'critical' if processing_failed_jobs > 0 else 'ok'},
		{'label': _('Pending jobs (current)'), 'value': processing_pending_jobs, 'status': 'warn' if processing_pending_jobs else 'ok'},
	]

	return {
		'total_registered_users': User.objects.count(),
		'active_users_30d': User.objects.filter(last_login__gte=month_cutoff).count(),
		'new_users_30d': User.objects.filter(date_joined__gte=month_cutoff).count(),
		'staff_users_count': User.objects.filter(is_staff=True).count(),
		'total_operations': total_operations,
		'pending_jobs': pending_jobs,
		'failed_jobs': failed_jobs,
		'draft_resumes_count': draft_resumes_count,
		'processing_total_operations': processing_total_operations,
		'processing_pending_jobs': processing_pending_jobs,
		'processing_failed_jobs': processing_failed_jobs,
		'total_points_balance': UserCredits.objects.aggregate(total=Sum('balance'))['total'] or 0,
		'total_points_spent_30d': points_spent_30d,
		'transactions_7d': PointsTransaction.objects.filter(created_at__gte=now - timedelta(days=7)).count(),
		'exempt_accounts_count': UserCredits.objects.filter(is_exempt=True).count(),
		'total_resumes': resumes.count(),
		'total_users': Resume.objects.values('user_id').distinct().count(),
		'public_count': resumes.filter(is_public=True).count(),
		'app_operations': app_operations,
		'app_center_items': app_center_items,
		'app_center_items_by_app': app_center_items_by_app,
		'recent_activity': recent_activity,
		'recent_errors': recent_errors,
		'quick_controls': quick_controls,
		'admin_shortcuts': admin_shortcuts,
		'top_active_users': top_active_users,
		'top_active_users_labels_json': json.dumps([row['username'] for row in top_active_users]),
		'top_active_users_data_json': json.dumps([row['total'] for row in top_active_users]),
		'health_checks': health_checks,
		'status_chart_labels_json': json.dumps([status_labels.get(r['status'], r['status']) for r in status_rows]),
		'status_chart_data_json': json.dumps([r['count'] for r in status_rows]),
		'language_chart_labels_json': json.dumps([language_labels.get(r['language'], r['language']) for r in language_rows]),
		'language_chart_data_json': json.dumps([r['count'] for r in language_rows]),
		'app_chart_labels_json': json.dumps(app_operations_labels),
		'app_chart_data_json': json.dumps(app_operations_data),
		'daily_chart_labels_json': json.dumps(daily_labels),
		'daily_chart_data_json': json.dumps(daily_data),
		'new_users_daily_chart_data_json': json.dumps(new_users_daily_data),
		'top_services_labels_json': json.dumps(top_service_labels),
		'top_services_data_json': json.dumps(top_service_data),
	}


def home(request):
	# Consume any queued messages so home never shows stale alerts.
	for _ in get_messages(request):
		pass
	return render(request, 'core/home.html')


def about(request):
	return render(request, 'core/about.html')


def _legal(request, page):
	"""The legal page of the request's operator: Banan's edition (Qatar riyals) has its own texts, under legal/gulf/."""
	from enjaz_operators import web
	folder = 'core/legal/gulf/' if web.operator_of(request).currency == 'QAR' else 'core/legal/'
	return render(request, f'{folder}{page}.html', {'contact_email': settings.CONTACT_EMAIL})


def terms(request):
	return _legal(request, 'terms')


def privacy(request):
	return _legal(request, 'privacy')


def refund_policy(request):
	return _legal(request, 'refund')


def contact(request):
	"""Public contact page: support email and WhatsApp."""
	from enjaz_operators import web
	op = web.operator_of(request)
	if op.key == 'jovia':
		email, whatsapp = settings.CONTACT_EMAIL, settings.CONTACT_WHATSAPP
	else:                                           # another operator's edition: its own support mailbox and phone
		email = op.email
		whatsapp = ''.join(c for c in (op.phones[0] if op.phones else '') if c.isdigit())
	return render(request, 'core/contact.html', {'contact_email': email, 'contact_whatsapp': whatsapp})


@login_required
def admin_dashboard(request):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	return _render_admin_dashboard_page(request, 'core/admin_dashboard.html')


@login_required
def admin_apps_center(request):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	return _render_admin_dashboard_page(request, 'core/admin_apps_center.html')


@login_required
def admin_apps_center_records(request, app_key):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	with override('en'):
		context = _build_admin_dashboard_context()
		app_operations = context.get('app_operations', [])
		app_map = {app['key']: app for app in app_operations}
		selected_app = app_map.get(app_key)
		if not selected_app:
			messages.error(request, _('Unknown app key.'))
			return redirect('core:admin_apps_center')

		q = request.GET.get('q', '').strip()
		all_items = context.get('app_center_items_by_app', {}).get(app_key, [])
		if q:
			q_lower = q.lower()
			all_items = [
				row for row in all_items
				if q_lower in (row.get('item') or '').lower()
				or q_lower in (row.get('user') or '').lower()
				or q_lower in (row.get('email') or '').lower()
			]
		context.update({
			'selected_app_key': app_key,
			'selected_app': selected_app,
			'selected_app_items': all_items,
			'search_query': q,
		})
		return render(request, 'core/admin_app_records.html', context)


@login_required
def admin_activity_center(request):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	with override('en'):
		user_query = request.GET.get('q', '').strip()

		activity_users_qs = User.objects.all()
		if user_query:
			activity_users_qs = activity_users_qs.filter(
				Q(username__icontains=user_query) | Q(email__icontains=user_query)
			)

		# Most recent activity (date and time) first; people with no activity at all come last
		activity_users_qs = (
			activity_users_qs.annotate(
				total=Count('auditlog'),
				last_activity=Max('auditlog__timestamp'),
			)
			.values('id', 'username', 'email', 'total', 'last_activity')
			.order_by(F('last_activity').desc(nulls_last=True), '-total', 'username')
		)

		query = request.GET.copy()
		query.pop('page', None)
		page_obj = Paginator(activity_users_qs, 25).get_page(request.GET.get('page', 1))     # same page size as Users & Balances

		context = _build_admin_dashboard_context()
		context.update({
			'activity_users': list(page_obj),
			'page_obj': page_obj,
			'querystring': query.urlencode(),
			'activity_search_query': user_query,
			'total_activity_events': AuditLog.objects.count(),
			'total_activity_users': page_obj.paginator.count,
			'users_with_activity_count': User.objects.filter(auditlog__isnull=False).distinct().count(),
			'today_activity_events': AuditLog.objects.filter(timestamp__date=timezone.localdate()).count(),
		})
		return render(request, 'core/admin_activity_center.html', context)


@login_required
def admin_activity_user_timeline(request, user_id):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	with override('en'):
		selected_user = get_object_or_404(User, pk=user_id)
		selected_user_logs = AuditLog.objects.select_related('user').filter(user_id=user_id).order_by('-timestamp')[:150]
		context = _build_admin_dashboard_context()
		context.update({
			'timeline_user': selected_user,
			'timeline_user_logs': selected_user_logs,
			'timeline_total_events': AuditLog.objects.filter(user_id=user_id).count(),
		})
		return render(request, 'core/admin_activity_timeline.html', context)


@login_required
def admin_system_center(request):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	return _render_admin_dashboard_page(request, 'core/admin_system_center.html')


@login_required
def admin_insights_center(request):
	if not request.user.is_superuser:
		return _admin_forbidden(request)

	return _render_admin_dashboard_page(request, 'core/admin_insights_center.html')


@login_required
def admin_users_points(request):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access the control dashboard.')
		return redirect('core:home')

	from apps.credits.models import UserCredits, PointsTransaction

	from django.db.models import Exists, F, OuterRef, Q
	from django.db.models.functions import Coalesce
	from apps.credits.models import TopUp

	get = request.GET
	q = get.get('q', '').strip()
	balance_f, exempt_f, paid_f = get.get('balance', ''), get.get('exempt', ''), get.get('paid', '')
	date_from, date_to = get.get('from', ''), get.get('to', '')
	sort = get.get('sort', 'newest')

	users_qs = User.objects.annotate(
		bal=Coalesce(F('credits__balance'), 0),
		has_paid=Exists(TopUp.objects.filter(user=OuterRef('pk'), status__in=PAID_STATUSES)),
	)
	if q:
		users_qs = users_qs.filter(Q(username__icontains=q) | Q(email__icontains=q))
	# Balance buckets follow the badge colours on the cards: red = empty, yellow = under 100 points, green = the rest
	if balance_f == 'empty':
		users_qs = users_qs.filter(bal__lte=0)
	elif balance_f == 'low':
		users_qs = users_qs.filter(bal__gt=0, bal__lt=100)
	elif balance_f == 'has':
		users_qs = users_qs.filter(bal__gte=100)
	if exempt_f == 'yes':
		users_qs = users_qs.filter(credits__is_exempt=True)
	elif exempt_f == 'no':
		users_qs = users_qs.exclude(credits__is_exempt=True)
	if paid_f == 'yes':
		users_qs = users_qs.filter(has_paid=True)
	elif paid_f == 'no':
		users_qs = users_qs.filter(has_paid=False)
	if date_from:
		users_qs = users_qs.filter(date_joined__date__gte=date_from) if _valid_date(date_from) else users_qs
	if date_to:
		users_qs = users_qs.filter(date_joined__date__lte=date_to) if _valid_date(date_to) else users_qs
	users_qs = users_qs.order_by(*{
		'oldest': ('id',), 'balance_high': ('-bal', '-id'), 'balance_low': ('bal', '-id'), 'name': ('username', 'id'),
	}.get(sort, ('-id',)))                                          # default: newest user first
	filters_active = any([q, balance_f, exempt_f, paid_f, date_from, date_to]) or sort not in ('', 'newest')
	query = get.copy()
	query.pop('page', None)
	querystring = query.urlencode()

	paginator   = Paginator(users_qs, 25)
	page_number = request.GET.get('page', 1)
	page_obj    = paginator.get_page(page_number)

	page_user_ids = [u.pk for u in page_obj]
	credits_map   = {
		uc.user_id: uc
		for uc in UserCredits.objects.filter(user_id__in=page_user_ids)
	}
	users_with_credits = [
		{
			'user': u,
			'balance': credits_map[u.pk].balance if u.pk in credits_map else 0,
			'is_exempt': credits_map[u.pk].is_exempt if u.pk in credits_map else False,
		}
		for u in page_obj
	]

	total_registered = User.objects.count()
	total_pts = sum(uc.balance for uc in UserCredits.objects.all())

	context = {
		'users_with_credits': users_with_credits,
		'page_obj': page_obj,
		'q': q,
		'f': {'balance': balance_f, 'exempt': exempt_f, 'paid': paid_f, 'from': date_from, 'to': date_to, 'sort': sort},
		'filters_active': filters_active,
		'querystring': querystring,
		'total_registered': total_registered,
		'total_pts': total_pts,
	}
	return render(request, 'core/admin_users_points.html', context)


def _valid_date(value):
	try:
		datetime.strptime(value, '%Y-%m-%d')
		return True
	except ValueError:
		return False


# Statuses of top-ups whose money was actually received (refunds and disputes happen after payment).
PAID_STATUSES = ('paid', 'partially_refunded', 'refunded', 'disputed')


def _payments_queryset(request):
	"""Top-ups filtered by the page's query string: status (default: received money), paid date range, user search."""
	from apps.credits.models import TopUp

	status = request.GET.get('status', 'received')
	qs = TopUp.objects.select_related('user')
	if status == 'received':
		qs = qs.filter(status__in=PAID_STATUSES)
	elif status != 'all':
		qs = qs.filter(status=status)
	date_from, date_to = request.GET.get('from', ''), request.GET.get('to', '')
	if date_from:
		qs = qs.filter(Q(paid_at__date__gte=date_from) | Q(paid_at__isnull=True, created_at__date__gte=date_from))
	if date_to:
		qs = qs.filter(Q(paid_at__date__lte=date_to) | Q(paid_at__isnull=True, created_at__date__lte=date_to))
	q = request.GET.get('q', '').strip()
	if q:
		qs = qs.filter(Q(user__username__icontains=q) | Q(user__email__icontains=q) |
		               Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q))
	return qs.order_by('-paid_at', '-created_at'), {'status': status, 'from': date_from, 'to': date_to, 'q': q}


def _payments_csv(qs):
	"""The filtered payments as a CSV file (UTF-8 with BOM so Excel shows Arabic names correctly)."""
	import csv
	from django.http import HttpResponse

	response = HttpResponse(content_type='text/csv; charset=utf-8')
	response['Content-Disposition'] = f'attachment; filename="payments-{timezone.now():%Y-%m-%d}.csv"'
	response.write('\ufeff')
	writer = csv.writer(response)
	writer.writerow(['Payment ID', 'Paid at (UTC)', 'Created at (UTC)', 'Username', 'Full name', 'Email', 'Amount',
	                 'Refunded', 'Net', 'Currency', 'Status', 'Provider', 'Stripe payment', 'Stripe session'])
	for t in qs.iterator():
		writer.writerow([
			t.pk, f'{t.paid_at:%Y-%m-%d %H:%M}' if t.paid_at else '', f'{t.created_at:%Y-%m-%d %H:%M}',
			t.user.username, t.user.get_full_name(), t.user.email,
			f'{t.amount_cents / 100:.2f}', f'{t.refunded_cents / 100:.2f}',
			f'{(t.amount_cents - t.refunded_cents) / 100:.2f}', t.currency.upper(),
			t.get_status_display(), t.get_provider_display(), t.payment_intent, t.stripe_session_id,
		])
	return response


@login_required
def admin_payments(request):
	"""Every balance purchase with its user and date, totals for the filtered period and a CSV export,
	so the platform owner can settle accounts with the payment account holder."""
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access the control dashboard.')
		return redirect('core:home')

	from apps.credits.models import TopUp

	qs, filters = _payments_queryset(request)
	if request.GET.get('export') == 'csv':
		return _payments_csv(qs)

	params = request.GET.copy()          # filters kept by the pagination and CSV links
	params.pop('page', None)
	params.pop('export', None)

	received = qs.filter(status__in=PAID_STATUSES)
	sums = received.aggregate(gross=Sum('amount_cents'), refunded=Sum('refunded_cents'))
	disputed = received.filter(status='disputed').aggregate(amount=Sum('amount_cents'), count=Count('id'))
	gross, refunded = sums['gross'] or 0, sums['refunded'] or 0
	labels = {'pending': _('Pending'), 'paid': _('Paid'), 'failed': _('Failed'), 'expired': _('Expired'),
	          'partially_refunded': _('Partially refunded'), 'refunded': _('Refunded'), 'disputed': _('Disputed')}
	page_obj = Paginator(qs, 50).get_page(request.GET.get('page', 1))
	for t in page_obj:
		t.status_label = labels.get(t.status, t.get_status_display())
	context = {
		'page_obj': page_obj,
		'filters': filters,
		'status_choices': [(value, labels.get(value, label)) for value, label in TopUp.STATUS_CHOICES],
		'count': received.count(),
		'gross': gross / 100,
		'refunded': refunded / 100,
		'disputed': (disputed['amount'] or 0) / 100,
		'disputed_count': disputed['count'],
		'net': (gross - refunded - (disputed['amount'] or 0)) / 100,
		'base_qs': params.urlencode(),
	}
	return render(request, 'core/admin_payments.html', context)


@login_required
def admin_preview_resume(request, pk, template_id=None):
	if not request.user.is_superuser:
		messages.error(request, 'Only superusers can access this preview.')
		return redirect('core:home')

	with override('en'):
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
