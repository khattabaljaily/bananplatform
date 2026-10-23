from django.conf import settings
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
