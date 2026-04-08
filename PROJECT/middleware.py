from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        _exempt = (
            '/auth/login/',
            '/auth/register/',
            '/auth/password-reset/',  # covers all sub-paths
            f'/{settings.SECRET_URL_PREFIX}/',  # Django admin handles its own auth
            '/static/',
            '/media/',
            '/cv/public/',  # public resume sharing
        )
        if any(path.startswith(p) for p in _exempt):
            return self.get_response(request)

        if not request.user.is_authenticated:
            return redirect(f"{reverse('accounts:login')}?next={path}")

        return self.get_response(request)
