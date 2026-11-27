from .retention import retention_days


def retention(request):
    """How long uploaded documents are kept, for the privacy notes on history pages."""
    return {'retention_days': retention_days()}


def brand(request):
    """{{ brand }}: the logos, icons, colours and sign-in texts of the operator serving this request (core/branding.py)."""
    from django.utils import translation
    from enjaz_operators import web
    from . import branding
    from django.core.exceptions import DisallowedHost
    try:
        key = web.operator_of(request).key
    except DisallowedHost:                    # an error page for a Host Django refuses: show the default look
        key = ''
    return {'brand': branding.for_operator(key, translation.get_language())}
