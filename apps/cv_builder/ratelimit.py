"""Soft per-user rate limits for free-but-CPU-heavy endpoints (PDF rendering on a small server)."""
import time

from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.utils.translation import gettext as _


def allowed(user, scope: str, limit: int, window: int = 3600) -> bool:
    """True while the user has made at most `limit` calls to `scope` in the current window."""
    key = f'rl:{scope}:{user.pk}:{int(time.time() // window)}'
    cache.add(key, 0, window + 60)
    try:
        return cache.incr(key) <= limit
    except ValueError:                      # key expired between add and incr
        cache.set(key, 1, window + 60)
        return True


def too_many_json():
    return JsonResponse({'ok': False, 'error': _('Too many requests. Please wait a little and try again.')}, status=429)


def too_many_http():
    return HttpResponse(_('Too many requests. Please wait a little and try again.'), status=429)
