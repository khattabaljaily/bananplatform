import os

from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.core.files.base import ContentFile
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .models import PDFCleanerJob
from .services import clean_pdf_to_docx


@login_required
def clean_view(request):
    if request.method == 'POST':
        document = request.FILES.get('document')
        if not document:
            return JsonResponse({'ok': False, 'error': _('Please select a PDF file.')})

        if not document.name.lower().endswith('.pdf'):
            return JsonResponse({'ok': False, 'error': _('Only PDF files are allowed.')})

        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'pdf_to_word_cleaner')
        if not cr['ok']:
            return JsonResponse({
                'ok': False,
                'error_code': 'insufficient_credits',
                'cost': cr['cost'],
                'balance': cr['balance'],
            }, status=402)

        job = PDFCleanerJob.objects.create(
            user=request.user,
            input_file=document,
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
    return render(request, 'pdf_cleaner/clean.html', {'recent': recent})


@login_required
@require_POST
def do_clean_view(request, pk):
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
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(PDFCleanerJob, pk=pk)
    else:
        job = get_object_or_404(PDFCleanerJob, pk=pk, user=request.user)
    return render(request, 'pdf_cleaner/result.html', {'job': job})


@login_required
def history_view(request):
    jobs = PDFCleanerJob.objects.filter(user=request.user)
    return render(request, 'pdf_cleaner/history.html', {'jobs': jobs})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    deleted_count, __ = PDFCleanerJob.objects.filter(user=request.user).delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})
