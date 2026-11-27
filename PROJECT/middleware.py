from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation

from apps.accounts.models import AuditLog
from apps.accounts.utils import build_activity_details, log_action


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        _exempt = (
            '/auth/login/',
            '/auth/register/',
            '/auth/password-reset/',
            '/i18n/',
            f'/{settings.SECRET_URL_PREFIX}/',
            '/static/',
            '/manifest.webmanifest',         # PWA files must load before sign-in
            '/sw.js',
            '/offline/',
            '/cv/public/',
            '/contact/',
            '/terms/',
            '/privacy/',
            '/refund-policy/',                      # public: people must be able to reach us before logging in
            '/credits/stripe/webhook/',      # Stripe is not logged in; the view authenticates by signature
        )
        if any(path.startswith(p) for p in _exempt):
            return self.get_response(request)

        if not request.user.is_authenticated:
            if path in ('/', '/about/'):            # general pages are public; every service behind them is not
                return self.get_response(request)
            return redirect(f"{reverse('accounts:login')}?next={path}")

        if request.user.is_superuser:
            translation.activate('en')
            request.LANGUAGE_CODE = 'en'

            superuser_dashboard = reverse('core:admin_dashboard')
            allowed_for_superuser = (
                superuser_dashboard,
                '/auth/admin/',
                '/auth/logout/',
                '/i18n/',
                '/credits/',
                '/cv/',
                '/contracts/',
                '/translate/',
                '/summarize/',
                '/compare/',
                '/car-compare/',
                '/ocr/',
                '/pdf-cleaner/',
                '/cv-analyze/',
                f'/{settings.SECRET_URL_PREFIX}/',
            )
            if not any(path.startswith(prefix) for prefix in allowed_for_superuser):
                return redirect(superuser_dashboard)

        return self.get_response(request)


class OperatorDomainMiddleware:
	"""An account belongs to one operator and is served on that operator's domain only: a signed-in user who arrives on
	the domain of another operator is signed out and sent to the sign-in page of their own operator's domain (when it
	has one), so the two editions never mix accounts, balances or documents. Hosts no operator owns (local, staging) pass."""

	def __init__(self, get_response):
		self.get_response = get_response

	def __call__(self, request):
		from apps.credits import edition
		from enjaz_operators import web
		from PROJECT import mailer
		operator = web.operator_of(request)
		token = edition.set_currency(edition.operator_currency(operator.key))   # this request's money and price list
		mail_token = mailer.set_operator(operator.key)                         # and the mailboxes mail leaves from
		try:
			return self._serve(request)
		finally:
			edition.reset(token)
			mailer.reset(mail_token)

	def _serve(self, request):
		user = getattr(request, 'user', None)
		if user is not None and user.is_authenticated and not user.is_superuser:
			from apps.accounts import operators
			host_op = operators.of_host(request)
			if host_op is not None and operators.of_user(user).key != host_op.key:
				own = operators.of_user(user)
				logout(request)
				domains = own.domains
				if domains:
					return redirect(f"{request.scheme}://{domains[0]}{reverse('accounts:login')}")
				return redirect('accounts:login')
		return self.get_response(request)


class UserActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.exempt_prefixes = (
            '/auth/login/',
            '/auth/register/',
            '/auth/logout/',
            '/i18n/',
            '/static/',
            '/media/',
        )

    def __call__(self, request):
        response = self.get_response(request)

        user = getattr(request, 'user', None)
        if not getattr(user, 'is_authenticated', False):
            return response

        if request.method == 'HEAD':
            return response

        path = request.path
        if any(path.startswith(prefix) for prefix in self.exempt_prefixes):
            return response

        log_action(
            request,
            user,
            AuditLog.USER_ACTIVITY,
            details=build_activity_details(request),
            path=path,
            method=request.method,
            status_code=getattr(response, 'status_code', None),
        )
        return response


class DocumentRetentionMiddleware:
    """Starts the document retention purge about once an hour (see apps/core/retention.py)."""
    def __init__(self, get_response):
        self.get_response = get_response
        self.enabled = getattr(settings, 'DOCUMENT_RETENTION_AUTORUN', True)

    def __call__(self, request):
        if self.enabled:
            from apps.core.retention import maybe_purge_in_background
            maybe_purge_in_background()
        return self.get_response(request)
