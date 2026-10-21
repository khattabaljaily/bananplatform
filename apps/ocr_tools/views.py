import os

from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .models import OCRJob
from .services import extract_text_from_document


@login_required
def extract_view(request):
    if request.method == 'POST':
        document = request.FILES.get('document')
        language_hint = (request.POST.get('language_hint') or 'auto').strip().lower()

        if not document:
            return JsonResponse({'ok': False, 'error': _('Please select a file.')})

        allowed_ext = ('.pdf', '.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp')
        if not document.name.lower().endswith(allowed_ext):
            return JsonResponse({'ok': False, 'error': _('Only PDF and image files are allowed.')})

        if language_hint not in {'auto', 'ar', 'en'}:
            language_hint = 'auto'

        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'ocr_extract')
        if not cr['ok']:
            return JsonResponse({
                'ok': False,
                'error_code': 'insufficient_credits',
                'cost': cr['cost'],
                'balance': cr['balance'],
            }, status=402)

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
    return render(request, 'ocr_tools/extract.html', {'recent': recent})


@login_required
@require_POST
def do_extract_view(request, pk):
    job = get_object_or_404(OCRJob, pk=pk, user=request.user, status=OCRJob.STATUS_PENDING)
    job.input_file.open('rb')
    file_bytes = job.input_file.read()
    file_name = os.path.basename(job.input_file.name)

    with job_run(request.user, 'ocr_extract', paid=job.credits_used) as run:
        result = extract_text_from_document(file_name, file_bytes, job.language_hint)
        if result['ok']:
            run.success()
    if result['ok']:
        extracted_text = result['text']
        txt_name = f'ocr_{job.pk}.txt'
        job.output_txt.save(txt_name, ContentFile(extracted_text.encode('utf-8')), save=False)
        job.extracted_text = extracted_text
        job.status = OCRJob.STATUS_COMPLETE
        job.error_message = ''
        job.save(update_fields=['output_txt', 'extracted_text', 'status', 'error_message'])
        return JsonResponse({'ok': True})

    job.status = OCRJob.STATUS_FAILED
    job.error_message = result['error']
    job.save(update_fields=['status', 'error_message'])
    return JsonResponse({'ok': False, 'error': result['error']})


@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(OCRJob, pk=pk)
    else:
        job = get_object_or_404(OCRJob, pk=pk, user=request.user)
    return render(request, 'ocr_tools/result.html', {'job': job})


@login_required
def history_view(request):
    jobs = OCRJob.objects.filter(user=request.user)
    return render(request, 'ocr_tools/history.html', {'jobs': jobs})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    deleted_count, __ = OCRJob.objects.filter(user=request.user).delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})


@login_required
def download_view(request, pk):
    job = get_object_or_404(OCRJob, pk=pk, user=request.user, status=OCRJob.STATUS_COMPLETE)
    if not job.output_txt:
        raise Http404
    job.output_txt.open('rb')
    response = FileResponse(job.output_txt, content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="ocr_{job.pk}.txt"'
    return response
