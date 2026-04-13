from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation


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
            '/media/',
            '/cv/public/',
        )
        if any(path.startswith(p) for p in _exempt):
            return self.get_response(request)

        if not request.user.is_authenticated:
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
