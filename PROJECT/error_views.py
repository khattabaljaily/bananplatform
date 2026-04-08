from django.shortcuts import render


def _render_error(request, *, status, code, title, message, hint):
    return render(
        request,
        'errors/error_page.html',
        {
            'error_status': status,
            'error_code': code,
            'error_title': title,
            'error_message': message,
            'error_hint': hint,
        },
        status=status,
    )


def bad_request(request, exception):
    return _render_error(
        request,
        status=400,
        code='400',
        title='Bad Request',
        message='The request could not be processed.',
        hint='Please refresh and try again. If this continues, contact support.',
    )


def permission_denied(request, exception):
    return _render_error(
        request,
        status=403,
        code='403',
        title='Access Denied',
        message='You do not have permission to view this page.',
        hint='Sign in with the correct account or return to a safe page.',
    )


def page_not_found(request, exception):
    return _render_error(
        request,
        status=404,
        code='404',
        title='Page Not Found',
        message='The page you requested does not exist.',
        hint='Check the URL or return to the dashboard.',
    )


def server_error(request):
    return _render_error(
        request,
        status=500,
        code='500',
        title='Server Error',
        message='Something went wrong on our side.',
        hint='Please try again in a moment.',
    )


def csrf_failure(request, reason=''):
    return _render_error(
        request,
        status=403,
        code='403',
        title='Security Check Failed',
        message='The request failed CSRF security validation.',
        hint='Refresh the page and submit again.',
    )
