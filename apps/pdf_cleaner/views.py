import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.core.files.base import ContentFile
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from apps.core import background, pagedesign
from apps.core.downloads import attachment
from apps.credits import claude
from apps.core.retention import delete_files

from .models import PDFCleanerJob
from .services import clean_pdf_to_docx
from .tasks import run_clean


def _tiers():
    """The tiers on offer: key → {service, price}. Premium needs ANTHROPIC_API_KEY."""
    from apps.credits.utils import get_service_cost
    tiers = {PDFCleanerJob.QUALITY_STANDARD: {'service': 'pdf_to_word_cleaner', 'price': get_service_cost('pdf_to_word_cleaner')}}
    if claude.is_enabled():
        tiers[PDFCleanerJob.QUALITY_PREMIUM] = {'service': 'pdf_cleaner_premium', 'price': get_service_cost('pdf_cleaner_premium')}
    return tiers


@login_required
def clean_view(request):
    if request.method == 'POST':
        document = request.FILES.get('document')
        if not document:
            return JsonResponse({'ok': False, 'error': _('Please select a PDF file.')})

        if not document.name.lower().endswith('.pdf'):
            return JsonResponse({'ok': False, 'error': _('Only PDF files are allowed.')})

        quality = request.POST.get('quality', PDFCleanerJob.QUALITY_STANDARD)
        if quality not in _tiers():
            return JsonResponse({'ok': False, 'error': _('This conversion option is not available.')})
        service, units, pages = _tiers()[quality]['service'], 1, 0
        if quality == PDFCleanerJob.QUALITY_PREMIUM:
            try:
                pages = pagedesign.pdf_page_count(document.read())
            except Exception:
                return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})
            finally:
                document.seek(0)
            if pages < 1 or pages > pagedesign.MAX_PAGES:
                return JsonResponse({'ok': False, 'error': _(
                    'Premium conversion supports up to %(n)s pages per file. Please split the document.') % {'n': pagedesign.MAX_PAGES}})
            units = pages

        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, service, units)
        if not cr['ok']:
            from apps.credits.utils import credit_error_response
            return credit_error_response(cr)

        job = PDFCleanerJob.objects.create(
            user=request.user,
            input_file=document,
            quality=quality,
            page_count=pages,
            status=PDFCleanerJob.STATUS_PENDING,
            credits_used=cr['cost'],
        )
        return JsonResponse({
            'ok': True,
            'pk': job.pk,
            'do_url': reverse('pdf_cleaner:do_clean', args=[job.pk]),
            'result_url': reverse('pdf_cleaner:result', args=[job.pk]),
        })

    recent = PDFCleanerJob.objects.filter(user=request.user)[:5]
    return render(request, 'pdf_cleaner/clean.html', {'recent': recent, 'tiers': _tiers(), 'premium_max_pages': pagedesign.MAX_PAGES})


@login_required
@require_POST
def do_clean_view(request, pk):
    owned = get_object_or_404(PDFCleanerJob, pk=pk, user=request.user, status=PDFCleanerJob.STATUS_PENDING)
    if owned.quality == PDFCleanerJob.QUALITY_PREMIUM:           # slow: runs in the background worker, the page polls `status`
        return background.start(request, PDFCleanerJob, pk, run_clean, 'pdf_cleaner:status', 'pdf_cleaner:result')
    job = get_object_or_404(PDFCleanerJob, pk=pk, user=request.user, status=PDFCleanerJob.STATUS_PENDING)
    job.input_file.open('rb')
    pdf_bytes = job.input_file.read()

    with job_run(request.user, 'pdf_to_word_cleaner', paid=job.credits_used) as run:
        result = clean_pdf_to_docx(pdf_bytes)
        if result['ok']:
            run.success()
    if result['ok']:
        output_name = f'{os.path.splitext(os.path.basename(job.input_file.name))[0]}_cleaned.docx'
        job.output_docx.save(output_name, ContentFile(result['docx_bytes']), save=False)
        job.extracted_chars = result['extracted_chars']
        job.status = PDFCleanerJob.STATUS_COMPLETE
        job.error_message = ''
        job.save(update_fields=['output_docx', 'extracted_chars', 'status', 'error_message'])
        return JsonResponse({'ok': True})

    job.status = PDFCleanerJob.STATUS_FAILED
    job.error_message = result['error']
    job.save(update_fields=['status', 'error_message'])
    return JsonResponse({'ok': False, 'error': result['error']})


@login_required
def status_view(request, pk):
    """AJAX: where a premium conversion is at; polled by the page while the worker runs it."""
    return background.status_view(request, PDFCleanerJob, pk, lambda job: job.service_key, 'pdf_cleaner:status', 'pdf_cleaner:result')


@login_required
@xframe_options_sameorigin
def preview_view(request, pk):
    """The rebuilt PDF shown inline (embedded in the result page)."""
    job = get_object_or_404(PDFCleanerJob, pk=pk, status=PDFCleanerJob.STATUS_COMPLETE)
    if job.user_id != request.user.id and not request.user.is_superuser:
        raise Http404
    if not job.output_pdf:
        raise Http404
    with job.output_pdf.open('rb') as f:
        response = HttpResponse(f.read(), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="preview.pdf"'
    return response


@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(PDFCleanerJob, pk=pk)
    else:
        job = get_object_or_404(PDFCleanerJob, pk=pk, user=request.user)
    return render(request, 'pdf_cleaner/result.html', {'job': job})


@login_required
def download_view(request, pk):
    """Serves the Word file to its owner. Media files are not served publicly in production."""
    job = get_object_or_404(PDFCleanerJob, pk=pk, user=request.user, status=PDFCleanerJob.STATUS_COMPLETE)
    if not job.output_docx or not job.output_docx.storage.exists(job.output_docx.name):
        messages.error(request, _('This Word file is no longer available. Please convert the PDF again.'))
        return redirect('pdf_cleaner:result', pk=pk)
    with job.output_docx.open('rb') as f:
        data = f.read()
    filename = f'{os.path.splitext(job.display_name)[0]}.docx'
    return attachment(data, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', filename)


@login_required
def history_view(request):
    jobs = PDFCleanerJob.objects.filter(user=request.user)
    return render(request, 'pdf_cleaner/history.html', {'jobs': jobs})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    jobs = PDFCleanerJob.objects.filter(user=request.user)
    for job in jobs:
        delete_files(job, ('input_file', 'output_docx', 'output_pdf'))
    deleted_count, __ = jobs.delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})
