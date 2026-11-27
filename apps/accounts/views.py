from django.contrib.auth import views as auth_views
from django.contrib.auth import get_user_model, login, logout as auth_logout, authenticate
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .forms import LoginForm, RegisterForm
from .models import AuditLog
from . import operators, otp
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
		get_or_create_credits(user)   # the welcome gift: by the credits signal, or after the e-mail code where one is required
		if otp.required():
			_send_otp(request, user)
			return redirect('accounts:verify_email')
		return redirect('core:home')

	from apps.credits.utils import format_usd, welcome_gift_points
	from apps.credits import edition
	return render(request, 'accounts/register.html', {
		'form': form, 'otp_required': otp.required(),
		'welcome_gift': format_usd(welcome_gift_points(edition.currency())) if otp.required() else ''})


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





class BrandedPasswordResetView(auth_views.PasswordResetView):
	"""Password reset whose mail carries the name of the operator's edition (Banan's, or Enjaz's default)."""

	def form_valid(self, form):
		from enjaz_operators import web
		op = web.operator_of(self.request)
		bound = web.bind(op)
		own = bool(op.brand())
		self.extra_email_context = {
			'brand_name': op.brand() or '',
			'brand_color': '#132539' if own else '',
			'developer_name': bound.developer if own else '', 'developer_url': bound.developer_url if own else ''}
		return super().form_valid(form)


def _send_otp(request, user):
	"""E-mail a code in the edition's name and language; False when the user asked too often."""
	from django.utils import translation
	from enjaz_operators import web
	op = web.operator_of(request)
	name = op.brand() or 'ENJAZPLATFORM'
	try:
		return otp.send_code(user, (translation.get_language() or 'en')[:2], name)
	except Exception:
		import logging
		logging.getLogger(__name__).exception('Could not send the verification code to user %s', user.pk)
		return None


@login_required(login_url='accounts:login')
@require_http_methods(['GET', 'POST'])
def verify_email_view(request):
	"""Enter the 6-digit code e-mailed to the user; ask for a new one."""
	user = request.user
	if otp.is_verified(user):
		return redirect('core:home')
	state = ''
	if request.method == 'POST':
		if 'resend' in request.POST:
			sent = _send_otp(request, user)
			state = 'sent' if sent else ('failed' if sent is None else 'wait')
		else:
			result = otp.check_code(user, request.POST.get('code', ''))
			if result == 'ok':
				return redirect('core:home')
			state = result
	elif not user.email_otps.exists():                 # an existing user who has never been asked
		_send_otp(request, user)
		state = 'sent'
	from apps.credits.utils import welcome_gift_points, get_or_create_credits
	from apps.credits import edition
	from apps.credits.utils import format_usd
	return render(request, 'accounts/verify_email.html', {
		'state': state, 'email_masked': otp.masked_email(user.email),
		'wait': otp.seconds_until_resend(user),
		'gift': format_usd(welcome_gift_points(get_or_create_credits(user).currency)) if get_or_create_credits(user).currency == edition.currency() else '',
	})
