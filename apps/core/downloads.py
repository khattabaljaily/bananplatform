from urllib.parse import quote

from django.http import HttpResponse


def attachment(data, content_type, filename):
    """A download response whose filename survives non-ASCII (e.g. Arabic) names."""
    response = HttpResponse(data, content_type=content_type)
    ext = filename.rsplit('.', 1)[-1]
    ascii_name = filename if filename.isascii() else f'download.{ext}'
    response['Content-Disposition'] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return response
