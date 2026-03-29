from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            return self.get_response(request)

        path = self._normalize_path(request.path_info)
        if self._is_exempt(path):
            return self.get_response(request)

        wants_json = (
            request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('Accept', '')
            or '/api/' in path
        )

        if wants_json:
            return JsonResponse({'success': False, 'error': _('Authentication required.')}, status=401)

        login_url = self._localized_login_url(request)
        return redirect(f"{login_url}?next={request.get_full_path()}")

    def _normalize_path(self, path):
        parts = [segment for segment in path.split('/') if segment]
        if parts and parts[0] in dict(settings.LANGUAGES):
            parts = parts[1:]
        return '/' + '/'.join(parts) + ('/' if parts else '')

    def _is_exempt(self, path):
        exempt_prefixes = (
            '/accounts/login/',
            '/accounts/logout/',
            '/i18n/',
            '/ddQ9r/',
            '/tools/surveys/f/',
            '/static/',
            '/favicon.ico',
        )
        return any(path.startswith(prefix) for prefix in exempt_prefixes)

    def _localized_login_url(self, request):
        lang = getattr(request, 'LANGUAGE_CODE', '')
        if lang and lang in dict(settings.LANGUAGES):
            return f'/{lang}/accounts/login/'
        return '/accounts/login/'
