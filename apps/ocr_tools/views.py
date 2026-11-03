import logging
import os

from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core import background, textdoc
from apps.core.downloads import attachment
from apps.core.retention import delete_files
from apps.core.textdoc_docx import build_docx

from .models import OCRJob
from .tasks import run_ocr

logger = logging.getLogger(__name__)

MAX_FILE_MB = 10
ALLOWED_EXTENSIONS = ('.pdf', '.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp')


@login_required
def extract_view(request):
    if request.method == 'POST':
        document = request.FILES.get('document')
        language_hint = (request.POST.get('language_hint') or 'auto').strip().lower()

        if not document:
            return JsonResponse({'ok': False, 'error': _('Please select a file.')})

        if not document.name.lower().endswith(ALLOWED_EXTENSIONS):
            return JsonResponse({'ok': False, 'error': _('Only PDF and image files are allowed.')})
        if not document.size:
            return JsonResponse({'ok': False, 'error': _('The file is empty.')})
        if document.size > MAX_FILE_MB * 1024 * 1024:
            return JsonResponse({'ok': False, 'error': _('File too large. Maximum size is %(mb)s MB.') % {'mb': MAX_FILE_MB}})

        if language_hint not in {'auto', 'ar', 'en'}:
            language_hint = 'auto'

        from apps.credits import docai_bridge
        data = document.read()
        try:
            if document.name.lower().endswith('.pdf'):
                size = docai_bridge.size_of_pdf(data)
                if size['pages_total'] > docai_bridge.MAX_PAGES:
                    return JsonResponse({'ok': False, 'error': _(
                        'This service reads up to %(n)s pages per file. Please split the document.') % {'n': docai_bridge.MAX_PAGES}})
            else:
                size = docai_bridge.size_of_image()
        except Exception:
            logger.exception('Could not read the uploaded file')
            return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})
        cr, answer = docai_bridge.charge_or_quote(request, 'ocr_extract', size)     # the price first, then the charge
        if answer is not None:
            return answer

        job = OCRJob.objects.create(
            user=request.user,
            input_file=document,
            language_hint=language_hint,
            status=OCRJob.STATUS_PENDING,
            credits_used=cr['cost'],
        )
        return JsonResponse({
            'ok': True,
            'pk': job.pk,
            'do_url': reverse('ocr_tools:do_extract', args=[job.pk]),
            'result_url': reverse('ocr_tools:result', args=[job.pk]),
        })

    recent = OCRJob.objects.filter(user=request.user)[:5]
    return render(request, 'ocr_tools/extract.html', {
        'recent': recent, 'max_file_mb': MAX_FILE_MB, 'accept': ','.join(ALLOWED_EXTENSIONS),
    })


@login_required
@require_POST
def do_extract_view(request, pk):
    """AJAX: start the job in the background worker. The page then polls `status`."""
    return background.start(request, OCRJob, pk, run_ocr, 'ocr_tools:status', 'ocr_tools:result')


@login_required
def status_view(request, pk):
    """AJAX: where the job is at; polled by the page while the worker runs it."""
    return background.status_view(request, OCRJob, pk, 'ocr_extract', 'ocr_tools:status', 'ocr_tools:result')


@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(OCRJob, pk=pk)
    else:
        job = get_object_or_404(OCRJob, pk=pk, user=request.user)
    blocks = textdoc.parse(job.extracted_text) if job.extracted_text else []
    plain = textdoc.plain_text(blocks)
    return render(request, 'ocr_tools/result.html', {
        'job':        job,
        'blocks':     blocks,
        'rtl':        textdoc.is_rtl(plain),
        'plain_text': plain,
        'word_count': len(plain.split()),
        'char_count': len(plain),
    })


@login_required
def history_view(request):
    jobs = OCRJob.objects.filter(user=request.user)
    return render(request, 'ocr_tools/history.html', {'jobs': jobs})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    jobs = OCRJob.objects.filter(user=request.user)
    for job in jobs:
        delete_files(job, ('input_file', 'output_txt'))
    deleted_count, __ = jobs.delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})


@login_required
def download_view(request, pk, fmt='txt'):
    job = get_object_or_404(OCRJob, pk=pk, user=request.user, status=OCRJob.STATUS_COMPLETE)
    text = job.extracted_text
    rtl = textdoc.is_rtl(text)
    base = os.path.splitext(job.display_name)[0] or f'ocr_{job.pk}'
    out_name = f'{base}_text'

    if fmt == 'docx':
        return attachment(build_docx(text, rtl),
                          'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                          f'{out_name}.docx')
    if fmt == 'pdf':
        from weasyprint import HTML
        html_str = render_to_string('core/textdoc/pdf.html', {
            'title':    out_name,
            'lang':     'ar' if rtl else 'en',
            'rtl':      rtl,
            'blocks':   textdoc.parse(text),
            'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
        })
        return attachment(HTML(string=html_str).write_pdf(), 'application/pdf', f'{out_name}.pdf')
    if fmt != 'txt':
        raise Http404
    # BOM so Windows Notepad opens Arabic text as UTF-8.
    plain = textdoc.plain_text(textdoc.parse(text))
    return attachment(('\ufeff' + plain).encode('utf-8'), 'text/plain; charset=utf-8', f'{out_name}.txt')
