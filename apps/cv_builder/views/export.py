import mimetypes
import os

from django.core.exceptions import SuspiciousFileOperation
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import override as translation_override, gettext as _
from django.views.decorators.clickjacking import xframe_options_exempt
from urllib.parse import urlparse
from weasyprint import HTML
from .. import ratelimit
from ..models import ResumeTemplate
from .helpers import (
    _SITE_QR_B64,
    _owned_resume,
    _resume_photo_src_for_pdf,
    _resume_render_context,
    with_screen_page_margins,
)


@login_required
def preview_resume(request, pk, template_id=None):
    resume = _owned_resume(request, pk)

    # /cv/<pk>/preview/ with no template → use the resume's own, else the smart design (generated for the person).
    if template_id is None:
        from .live import preview_template_for
        template = preview_template_for(resume)
        if not template:
            messages.info(request, _('Choose a template to preview your resume.'))
            return redirect('cv_builder:choose_template', pk=pk)
        return redirect('cv_builder:preview_resume_with_template', pk=pk, template_id=template.pk)

    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    preview_document_url = reverse(
        'cv_builder:preview_resume_document',
        kwargs={'pk': resume.pk, 'template_id': selected_template.pk},
    )
    export_pdf_url = reverse(
        'cv_builder:export_pdf_with_template',
        kwargs={'pk': resume.pk, 'template_id': selected_template.pk},
    )

    context = _resume_render_context(resume, selected_template)
    context.update({
        'resume': resume,
        'selected_template': selected_template,
        'for_pdf': False,
        'preview_document_url': preview_document_url,
        'export_pdf_url': export_pdf_url,
    })
    if selected_template.template_file == 'engine.html':
        from .. import design as D
        context['design_panel'] = {
            'current': {k: context['design'][k] for k in D.OPTIONS} | context['design'].get('custom', {}),
            'colors': {'primary': context['design']['colors']['primary'], 'accent': context['design']['colors']['accent']},
            'palettes': [(name, p['primary'], p['accent']) for name, p in D.PALETTES.items()],
            'urls': {
                'update': reverse('cv_builder:design_update', args=[pk]),
                'shuffle': reverse('cv_builder:design_shuffle', args=[pk]),
                'ai': reverse('cv_builder:design_ai', args=[pk]),
                'fit': reverse('cv_builder:design_fit', args=[pk]),
            },
        }
    return render(request, 'cv_builder/preview.html', context)




@login_required
@xframe_options_exempt
def preview_resume_document(request, pk, template_id):
    resume = _owned_resume(request, pk)
    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)

    context = _resume_render_context(resume, selected_template)
    context.update({
        'resume': resume,
        'selected_template': selected_template,
        'for_pdf': False,
        'site_qr': _SITE_QR_B64,
    })

    tpl = f'cv_builder/pdf_templates/{selected_template.template_file}'
    return HttpResponse(with_screen_page_margins(render_to_string(tpl, context, request=request)))


def _local_resource(url):
    """Resolve /static/ and /media/ URLs straight from disk. Returns a dict or None."""
    from django.contrib.staticfiles import finders

    parsed = urlparse(url)
    path = (parsed.path or '').lstrip('/')

    if not path:
        return None

    static_url = (settings.STATIC_URL or '/static/').lstrip('/')
    if path.startswith(static_url):
        rel = path[len(static_url):]
        try:
            found = finders.find(rel)
        except SuspiciousFileOperation:      # '..' escape attempt
            return None
        if not found and getattr(settings, 'STATIC_ROOT', None):
            # Production URLs carry a collectstatic hash (Font.abc123.ttf) that source-dir finders do not know,
            # so look in the collected files directly (no HTTP round-trip to ourselves).
            root = os.path.normpath(str(settings.STATIC_ROOT))
            candidate = os.path.normpath(os.path.join(root, rel))
            if candidate.startswith(root + os.sep) and os.path.isfile(candidate):
                found = candidate
        if found:
            with open(found, 'rb') as f:
                data = f.read()
            mime = 'application/octet-stream'
            if found.endswith('.ttf'):
                mime = 'font/truetype'
            elif found.endswith('.woff2'):
                mime = 'font/woff2'
            elif found.endswith('.png'):
                mime = 'image/png'
            elif found.endswith('.jpg') or found.endswith('.jpeg'):
                mime = 'image/jpeg'
            return {'content': data, 'mime_type': mime}

    media_url = (settings.MEDIA_URL or '/media/').lstrip('/')
    if path.startswith(media_url):
        rel = path[len(media_url):].lstrip('/')
        media_root = os.path.normpath(str(settings.MEDIA_ROOT))
        media_file = os.path.normpath(os.path.join(media_root, rel))
        if media_file.startswith(media_root + os.sep) and os.path.exists(media_file):
            with open(media_file, 'rb') as f:
                data = f.read()
            mime, _ = mimetypes.guess_type(media_file)
            return {'content': data, 'mime_type': mime or 'application/octet-stream'}

    marker = f"/{media_url}"
    if marker in f"/{path}":
        rel = f"/{path}".split(marker, 1)[1].lstrip('/')
        media_root = os.path.normpath(str(settings.MEDIA_ROOT))
        media_file = os.path.normpath(os.path.join(media_root, rel))
        if media_file.startswith(media_root + os.sep) and os.path.exists(media_file):
            with open(media_file, 'rb') as f:
                data = f.read()
            mime, _ = mimetypes.guess_type(media_file)
            return {'content': data, 'mime_type': mime or 'application/octet-stream'}

    return None


def _make_url_fetcher():
    """
    WeasyPrint url_fetcher serving local static/media files from disk (no HTTP round-trip).
    Prefers the URLFetcher class API (WeasyPrint >= 68; the old function API is still importable in 68.x
    but silently fails to load fonts there) and falls back to the function API for older versions.
    """
    try:
        from weasyprint.urls import URLFetcher, URLFetcherResponse
    except ImportError:  # WeasyPrint < 68
        from weasyprint.urls import default_url_fetcher

        def fetcher(url):
            return _local_resource(url) or default_url_fetcher(url)
        return fetcher

    class LocalFirstFetcher(URLFetcher):
        def fetch(self, url, headers=None):
            res = _local_resource(url)
            if res:
                return URLFetcherResponse(url, body=res['content'], headers={'Content-Type': res['mime_type']})
            return super().fetch(url, headers)
    return LocalFirstFetcher()


@login_required
def export_pdf(request, pk, template_id=None):
    resume = _owned_resume(request, pk)
    if template_id is None:
        from .live import preview_template_for
        template = preview_template_for(resume)
        if not template:
            messages.info(request, _('Please choose a template before download.'))
            return redirect('cv_builder:choose_template', pk=pk)
        return redirect('cv_builder:export_pdf_with_template', pk=pk, template_id=template.pk)
    selected_template = get_object_or_404(ResumeTemplate, pk=template_id, is_active=True)
    if not ratelimit.allowed(request.user, 'pdf', 60):
        return ratelimit.too_many_http()

    tpl = 'cv_builder/pdf_templates/engine.html'
    if selected_template:
        tpl = f'cv_builder/pdf_templates/{selected_template.template_file}'

    context = _resume_render_context(resume, selected_template)
    context['for_pdf'] = True
    context['site_qr'] = _SITE_QR_B64
    context['personal_photo_src'] = _resume_photo_src_for_pdf(resume)
    context['font_dir'] = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo')
    pdf_lang = resume.language if resume.language else 'en'
    with translation_override(pdf_lang):
        html_string = render_to_string(tpl, context, request=request)

    url_fetcher = _make_url_fetcher()

    pdf = HTML(
        string=html_string,
        base_url=request.build_absolute_uri('/'),
        url_fetcher=url_fetcher,
    ).write_pdf()
    filename = f"resume_{resume.slug}.pdf"
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
