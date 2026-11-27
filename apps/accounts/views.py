from django.contrib.auth import get_user_model, login, logout as auth_logout, authenticate
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .forms import LoginForm, RegisterForm
from .models import AuditLog
from . import operators
from .utils import log_action
from apps.credits.utils import get_or_create_credits


User = get_user_model()


@require_http_methods(['GET', 'POST'])
def login_view(request):
	if request.user.is_authenticated:
		if request.user.is_superuser:
			return redirect('core:admin_dashboard')
		return redirect('core:home')

	next_url = request.GET.get('next') or request.POST.get('next') or ''
	form = LoginForm(request.POST or None)

	if request.method == 'POST' and form.is_valid():
		email = form.cleaned_data['email'].lower().strip()
		password = form.cleaned_data['password']

		try:
			user_obj = User.objects.get(email=email)
			if not user_obj.is_active:
				form.add_error(None, 'This account has been disabled.')
			elif user_obj.check_password(password):
				login(request, user_obj, backend='django.contrib.auth.backends.ModelBackend')
				log_action(request, user_obj, AuditLog.LOGIN_SUCCESS)
				if user_obj.is_superuser:
					return redirect(next_url or 'core:admin_dashboard')
				return redirect(next_url or 'core:home')
			else:
				log_action(request, user_obj, AuditLog.LOGIN_FAILURE, 'Wrong password')
				form.add_error(None, 'Invalid email or password.')
		except User.DoesNotExist:
			log_action(request, None, AuditLog.LOGIN_FAILURE, f'Email not found: {email}')
			form.add_error(None, 'Invalid email or password.')

	return render(request, 'accounts/login.html', {'form': form, 'next_url': next_url})


@require_http_methods(['GET', 'POST'])
def register_view(request):
	if request.user.is_authenticated:
		return redirect('core:home')

	form = RegisterForm(request.POST or None, operator=operators.of_host(request))

	if request.method == 'POST' and form.is_valid():
		email = form.cleaned_data['email']
		password = form.cleaned_data['password']

		user = User.objects.create_user(
			username=email,
			email=email,
			password=password,
			is_active=True,
		)
		operators.assign(user, form.cleaned_data['country'], request)
		login(request, user, backend='django.contrib.auth.backends.ModelBackend')
		log_action(request, user, AuditLog.REGISTER, f'New registration: {email}')
		get_or_create_credits(user)   # the welcome gift is granted once, by the credits signal, from PointsConfig.new_user_gift
		return redirect('core:home')

	return render(request, 'accounts/register.html', {'form': form})


@login_required(login_url='accounts:login')
@require_http_methods(['GET'])
def logout_view(request):
	log_action(request, request.user, AuditLog.LOGOUT)
	auth_logout(request)
	return redirect('accounts:login')


# ── Admin views ────────────────────────────────────────────────

@login_required(login_url='accounts:login')
@require_http_methods(['GET'])
def admin_dashboard(request):
	if not request.user.is_staff:
		return redirect('core:home')
	users = User.objects.all().order_by('-date_joined')
	return render(request, 'accounts/admin_dashboard.html', {
		'users': users,
		'total_users': users.count(),
		'active_users_count': users.filter(is_active=True).count(),
	})


@login_required(login_url='accounts:login')
@require_http_methods(['GET'])
def admin_audit_logs(request):
	if not request.user.is_staff:
		return redirect('core:home')

	action_filter = request.GET.get('action', '')
	user_filter = request.GET.get('user', '')
	logs = AuditLog.objects.all()
	if action_filter:
		logs = logs.filter(action=action_filter)
	if user_filter == 'unknown':
		logs = logs.filter(user__isnull=True)
	elif user_filter:
		logs = logs.filter(user_id=user_filter)

	user_filter_options = User.objects.filter(auditlog__isnull=False).distinct().order_by('username')

	return render(request, 'accounts/audit_logs.html', {
		'logs': logs.order_by('-timestamp')[:1000],
		'action_choices': AuditLog.ACTION_CHOICES,
		'current_filter': action_filter,
		'current_user_filter': user_filter,
		'user_filter_options': user_filter_options,
	})


@login_required(login_url='accounts:login')
@require_http_methods(['POST'])
def admin_toggle_user(request, user_id):
	if not request.user.is_staff:
		return JsonResponse({'ok': False, 'error': 'Unauthorized'}, status=403)
	user = get_object_or_404(User, pk=user_id)
	if user.is_staff:
		return JsonResponse({'ok': False, 'error': 'Cannot disable staff account'}, status=400)
	user.is_active = not user.is_active
	user.save(update_fields=['is_active'])
	action = AuditLog.USER_ACTIVATED if user.is_active else AuditLog.USER_DEACTIVATED
	log_action(request, request.user, action, f'Toggled user: {user.email}')
	return JsonResponse({'ok': True, 'is_active': user.is_active})


@login_required(login_url='accounts:login')
@require_http_methods(['POST'])
def admin_delete_user(request, user_id):
	if not request.user.is_staff:
		return JsonResponse({'ok': False, 'error': 'Unauthorized'}, status=403)
	user = get_object_or_404(User, pk=user_id)
	if user.is_staff:
		return JsonResponse({'ok': False, 'error': 'Staff account cannot be deleted.'}, status=400)
	email = user.email
	user.delete()
	log_action(request, request.user, AuditLog.USER_DELETED, f'Deleted user: {email}')
	return JsonResponse({'ok': True})



