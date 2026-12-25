"""
robots.txt and sitemap.xml for search engines. Both must be readable without signing in
(see LoginRequiredMiddleware) and list only the public pages.
"""
from xml.sax.saxutils import escape

from django.conf import settings
from django.http import HttpResponse
from django.urls import reverse

PUBLIC_PAGES = ('core:home', 'core:about', 'core:contact', 'core:terms', 'core:privacy', 'core:refund_policy')

# Never list the admin address here: robots.txt is public.
# /cv/ includes /cv/public/: a CV shared by link holds personal data and should not be crawled.
DISALLOWED = ('/auth/login/?', '/i18n/', '/dashboard/', '/credits/', '/cv/')


def _site_url(request):
    # The proxy reaches us over plain http, so request.scheme is not the visitor's scheme in production.
    scheme = request.scheme if settings.DEBUG else 'https'
    return f'{scheme}://{request.get_host()}'


def robots_txt(request):
    lines = ['User-agent: *', *(f'Disallow: {path}' for path in DISALLOWED), '',
             f"Sitemap: {_site_url(request)}{reverse('core:sitemap_xml')}", '']
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')


def sitemap_xml(request):
    site = _site_url(request)
    urls = ''.join(f'  <url><loc>{escape(site + reverse(name))}</loc></url>\n' for name in PUBLIC_PAGES)
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')
    return HttpResponse(body, content_type='application/xml; charset=utf-8')
