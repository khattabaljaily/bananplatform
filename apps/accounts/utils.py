from .models import AuditLog


SENSITIVE_POST_KEYS = {
    'csrfmiddlewaretoken',
    'password',
    'password1',
    'password2',
    'new_password1',
    'new_password2',
    'old_password',
}


def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0]
    return request.META.get('REMOTE_ADDR')


def build_activity_details(request):
    details = []
    resolver_match = getattr(request, 'resolver_match', None)
    if resolver_match:
        view_name = resolver_match.view_name or resolver_match.url_name
        if view_name:
            details.append(f'View: {view_name}')

    query_string = request.META.get('QUERY_STRING', '').strip()
    if query_string:
        details.append(f'Query: {query_string[:200]}')

    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        if hasattr(request, 'POST'):
            field_names = [
                key for key in request.POST.keys()
                if key not in SENSITIVE_POST_KEYS
            ]
            if field_names:
                details.append(f'Fields: {", ".join(field_names[:8])}')

    return ' • '.join(details)


def log_action(request, user, action, details='', path='', method='', status_code=None):
    AuditLog.objects.create(
        user=user,
        action=action,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
        details=details,
        path=path[:255],
        method=method[:10],
        status_code=status_code,
    )
