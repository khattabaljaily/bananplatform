import io
import json
import logging
import os
import uuid

from django.core.files.base import ContentFile
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from apps.core import background, languages, textdoc
from apps.credits import claude
from apps.core.downloads import attachment
from apps.core.textdoc_docx import build_docx

from . import services
from .models import Translation
from .tasks import run_translation

logger = logging.getLogger(__name__)

MAX_FILE_MB       = 5
ALLOWED_EXTENSIONS = {'.pdf', '.docx'}
PASTED_FILENAME    = 'pasted_text.txt'     # stored name of jobs made when pasting text was still possible


# ─────────────────────────────────────────────────────
#  Step 1 — upload & extract
# ─────────────────────────────────────────────────────

def _tiers():
    """The tiers on offer: key → price info. Claude tiers need ANTHROPIC_API_KEY."""
    from apps.credits.utils import get_service_cost
    tiers = {Translation.QUALITY_STANDARD: {'service': 'translate', 'price': get_service_cost('translate')}}
    if claude.is_enabled():
        tiers[Translation.QUALITY_FORMATTED] = {'service': 'translate_pdf', 'price': get_service_cost('translate_pdf')}
        tiers[Translation.QUALITY_PREMIUM] = {'service': 'translate_premium', 'price': get_service_cost('translate_premium')}
    return tiers


@login_required
def translate_view(request):
    """GET: upload form.  POST (AJAX): read the file and answer its price; POSTed again with `confirm` = that price,
    charge it and create the job."""
    if request.method == 'POST':
        source_lang = request.POST.get('source_lang', 'ar')
        target_lang = request.POST.get('target_lang', 'en')
        quality     = request.POST.get('quality', Translation.QUALITY_STANDARD)

        if source_lang == target_lang or {source_lang, target_lang} - languages.CODES:
            return JsonResponse({'ok': False, 'error': _('Source and target languages must be different.')})
        if quality not in _tiers():
            return JsonResponse({'ok': False, 'error': _('This translation option is not available.')})

        file = request.FILES.get('document')
        if not file:
            return JsonResponse({'ok': False, 'error': _('Please select a file.')})

        ext = os.path.splitext(file.name)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return JsonResponse({'ok': False, 'error': _('Only .docx and .pdf files are allowed.')})
        if quality == Translation.QUALITY_PREMIUM and ext != '.pdf':
            return JsonResponse({'ok': False, 'error': _('Premium translation needs a PDF file. Save your document as PDF and upload it again.')})
        if file.size > MAX_FILE_MB * 1024 * 1024:
            return JsonResponse({'ok': False, 'error': _('File too large. Maximum size is %(mb)s MB.') % {'mb': MAX_FILE_MB}})

        from apps.credits import docai_bridge
        data = file.read()
        try:
            if ext == '.pdf':
                size = docai_bridge.size_of_pdf(data)
                if size['pages_total'] > docai_bridge.MAX_PAGES:
                    return JsonResponse({'ok': False, 'error': _(
                        'This service reads up to %(n)s pages per file. Please split the document.') % {'n': docai_bridge.MAX_PAGES}})
                text = (textdoc.extract_pdf(io.BytesIO(data)) if quality == Translation.QUALITY_PREMIUM   # kept for the Original tab; may be empty (scans)
                        else services.extract_text_from_pdf(io.BytesIO(data)))
            else:
                text = services.extract_text_from_docx(io.BytesIO(data))
                size = docai_bridge.size_of_text(text)
                if size['pages'] > docai_bridge.MAX_PAGES:
                    return JsonResponse({'ok': False, 'error': _(
                        'This service reads up to %(n)s pages per file. Please split the document.') % {'n': docai_bridge.MAX_PAGES}})
            if quality != Translation.QUALITY_PREMIUM and not text.strip():
                return JsonResponse({'ok': False, 'error': _('The file appears to be empty or contains only images.')})
        except Exception:
            logger.exception('Text extraction failed')
            return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})

        service = _tiers()[quality]['service']
        cr, answer = docai_bridge.charge_or_quote(request, service, size, target_lang)     # the price first, then the charge
        if answer is not None:
            return answer
        pages = cr['pages']

        job = Translation(
            user=request.user, original_filename=file.name, source_lang=source_lang, target_lang=target_lang,
            quality=quality, page_count=pages, original_text=text,
            status=Translation.STATUS_PENDING, credits_used=cr['cost'],
        )
        if ext == '.pdf':                                       # every option reads the PDF itself
            job.source_file.save(f'{uuid.uuid4().hex}.pdf', ContentFile(data), save=False)
        job.save()
        return JsonResponse({
            'ok':        True,
            'pk':        job.pk,
            'do_url':    reverse('translator:do_translate', args=[job.pk]),
            'result_url': reverse('translator:result', args=[job.pk]),
        })

    # Into the visitor's language; from Arabic for the English and Arabic pages (the platform's usual pair), else from English.
    ui = languages.supported(request.LANGUAGE_CODE)
    default_target = 'en' if ui == 'ar' else ui
    default_source = 'ar' if ui in ('ar', 'en') else 'en'
    recent = Translation.objects.filter(user=request.user)[:5]
    return render(request, 'translator/translate.html', {
        'recent': recent, 'tiers': _tiers(), 'premium_max_pages': services.PREMIUM_MAX_PAGES,
        'default_source': default_source, 'default_target': default_target,
    })


# ─────────────────────────────────────────────────────
#  Step 2 — start the translation (background worker, or inline without one)
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_translate(request, pk):
    """AJAX: start the AI translation of a pending job. The page then polls `status`."""
    return background.start(request, Translation, pk, run_translation, 'translator:status', 'translator:result')


@login_required
def status_view(request, pk):
    """AJAX: where a translation is at; polled by the page while the worker runs it."""
    return background.status_view(request, Translation, pk, lambda job: job.service_key, 'translator:status', 'translator:result')


# ─────────────────────────────────────────────────────
#  Result page
# ─────────────────────────────────────────────────────

@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(Translation, pk=pk)
    else:
        job = get_object_or_404(Translation, pk=pk, user=request.user)
    blocks = textdoc.parse(job.translated_text) if job.translated_text else []
    return render(request, 'translator/result.html', {
        'job':             job,
        'is_pasted':       job.original_filename == PASTED_FILENAME,
        'blocks':          blocks,
        'original_blocks': textdoc.parse(job.original_text),
        'plain_text':      textdoc.plain_text(blocks),
        'target_rtl':      languages.is_rtl(job.target_lang),
        'source_rtl':      languages.is_rtl(job.source_lang),
    })


# ─────────────────────────────────────────────────────
#  Download
# ─────────────────────────────────────────────────────

@login_required
def download_view(request, pk, fmt):
    job = get_object_or_404(Translation, pk=pk, user=request.user, status=Translation.STATUS_COMPLETE)
    if job.original_filename == PASTED_FILENAME:
        base_name = 'translation'
    else:
        base_name = os.path.splitext(job.original_filename)[0]
    out_name = f'{base_name}_{job.target_lang}'

    if fmt == 'docx':
        return attachment(
            _word_bytes(job),
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            f'{out_name}.docx',
        )

    if fmt == 'pdf':
        if job.output_pdf:
            return attachment(_stored_pdf(job), 'application/pdf', f'{out_name}.pdf')
        return attachment(services.render_text_pdf(job.translated_text, job.target_lang, out_name),
                          'application/pdf', f'{out_name}.pdf')

    text = textdoc.plain_text(textdoc.parse(job.translated_text))
    # BOM so Windows Notepad and Excel open Arabic text as UTF-8.
    return attachment(('\ufeff' + text).encode('utf-8'), 'text/plain; charset=utf-8', f'{out_name}.txt')


def _word_bytes(job):
    """Premium: the Word copy follows the PDF's design. Anything else (and premium jobs from before this existed): structured text."""
    if job.design:
        try:
            from . import design_docx
            return design_docx.build(json.loads(job.design))
        except Exception:
            logger.exception('Design Word export failed for translation %s; falling back to structured text', job.pk)
    return build_docx(job.translated_text, languages.is_rtl(job.target_lang))


def _stored_pdf(job):
    job.output_pdf.open('rb')
    try:
        return job.output_pdf.read()
    finally:
        job.output_pdf.close()


@login_required
@xframe_options_sameorigin
def preview_view(request, pk):
    """The result PDF shown inline (embedded in the result page)."""
    job = get_object_or_404(Translation, pk=pk, status=Translation.STATUS_COMPLETE)
    if job.user_id != request.user.id and not request.user.is_superuser:
        raise Http404
    if not job.output_pdf:
        raise Http404
    response = HttpResponse(_stored_pdf(job), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="translation.pdf"'
    return response


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    translations = Translation.objects.filter(user=request.user)
    return render(request, 'translator/history.html', {'translations': translations})
