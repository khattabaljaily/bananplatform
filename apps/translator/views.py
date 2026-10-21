import logging
import os

from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import services
from .models import Translation

logger = logging.getLogger(__name__)

MAX_FILE_MB       = 5
ALLOWED_EXTENSIONS = {'.pdf', '.docx'}


# ─────────────────────────────────────────────────────
#  Step 1 — upload & extract
# ─────────────────────────────────────────────────────

@login_required
def translate_view(request):
    """GET: upload form.  POST (AJAX): extract text, deduct credits, create job."""
    if request.method == 'POST':
        source_lang = request.POST.get('source_lang', 'ar')
        target_lang = request.POST.get('target_lang', 'en')
        input_type  = request.POST.get('input_type', 'file')  # 'file' or 'paste'

        if source_lang == target_lang:
            return JsonResponse({'ok': False, 'error': _('Source and target languages must be different.')})

        # ── Paste mode ──────────────────────────────────────
        if input_type == 'paste':
            text = request.POST.get('paste_text', '').strip()
            if not text:
                return JsonResponse({'ok': False, 'error': _('Please enter text to translate.')})
            if len(text) > 20_000:
                return JsonResponse({'ok': False, 'error': _('Text is too long. Maximum is 20,000 characters.')})
            filename = 'pasted_text.txt'

        # ── File mode ────────────────────────────────────────
        else:
            file = request.FILES.get('document')
            if not file:
                return JsonResponse({'ok': False, 'error': _('Please select a file.')})

            ext = os.path.splitext(file.name)[1].lower()
            if ext not in ALLOWED_EXTENSIONS:
                return JsonResponse({'ok': False, 'error': _('Only .docx and .pdf files are allowed.')})

            if file.size > MAX_FILE_MB * 1024 * 1024:
                return JsonResponse({'ok': False, 'error': _('File too large. Maximum size is %(mb)s MB.') % {'mb': MAX_FILE_MB}})

            try:
                if ext == '.pdf':
                    text = services.extract_text_from_pdf(file)
                else:
                    text = services.extract_text_from_docx(file)
            except Exception:
                logger.exception('Text extraction failed')
                return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})

            if not text.strip():
                return JsonResponse({'ok': False, 'error': _('The file appears to be empty or contains only images.')})

            filename = file.name

        # Credits check & deduction: one unit per ~1500-word chunk (= one AI call), capped so cost stays bounded
        from apps.credits import limits
        from apps.credits.utils import check_and_deduct
        units = services.count_chunks(text)
        if units > limits.for_service('translate').max_units:
            return JsonResponse({'ok': False, 'error': _(
                'This document is too long to translate in one go (maximum about %(words)s words). Please split it.'
            ) % {'words': limits.for_service('translate').max_units * 1500}})
        cr = check_and_deduct(request.user, 'translate', units)
        if not cr['ok']:
            return JsonResponse({
                'ok':         False,
                'error_code': 'insufficient_credits',
                'cost':       cr['cost'],
                'balance':    cr['balance'],
            }, status=402)

        # Save pending job
        job = Translation.objects.create(
            user              = request.user,
            original_filename = filename,
            source_lang       = source_lang,
            target_lang       = target_lang,
            original_text     = text,
            status            = Translation.STATUS_PENDING,
            credits_used      = cr['cost'],
        )
        return JsonResponse({
            'ok':        True,
            'pk':        job.pk,
            'do_url':    reverse('translator:do_translate', args=[job.pk]),
            'result_url': reverse('translator:result', args=[job.pk]),
        })

    recent = Translation.objects.filter(user=request.user)[:5]
    return render(request, 'translator/translate.html', {'recent': recent})


# ─────────────────────────────────────────────────────
#  Step 2 — run DeepSeek translation
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_translate(request, pk):
    """AJAX: run the actual AI translation for a pending job."""
    job = get_object_or_404(Translation, pk=pk, user=request.user, status=Translation.STATUS_PENDING)

    with job_run(request.user, 'translate', paid=job.credits_used, units=services.count_chunks(job.original_text)) as run:
        result = services.translate_document(job.original_text, job.source_lang, job.target_lang)
        if result['ok']:
            run.success()

    if result['ok']:
        job.translated_text = result['content']
        job.status          = Translation.STATUS_COMPLETE
        job.save(update_fields=['translated_text', 'status'])
        return JsonResponse({'ok': True})
    else:
        job.status = Translation.STATUS_FAILED
        job.save(update_fields=['status'])
        return JsonResponse({'ok': False, 'error': result['error']})


# ─────────────────────────────────────────────────────
#  Result page
# ─────────────────────────────────────────────────────

@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(Translation, pk=pk)
    else:
        job = get_object_or_404(Translation, pk=pk, user=request.user)
    return render(request, 'translator/result.html', {'job': job})


# ─────────────────────────────────────────────────────
#  Download
# ─────────────────────────────────────────────────────

@login_required
def download_view(request, pk, fmt):
    job       = get_object_or_404(Translation, pk=pk, user=request.user, status=Translation.STATUS_COMPLETE)
    base_name = os.path.splitext(job.original_filename)[0]
    out_name  = f'{base_name}_translated_{job.target_lang}'

    if fmt == 'docx':
        content  = services.build_docx(job.translated_text)
        response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        response['Content-Disposition'] = f'attachment; filename="{out_name}.docx"'
        return response

    # Plain text
    response = HttpResponse(job.translated_text, content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{out_name}.txt"'
    return response


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    translations = Translation.objects.filter(user=request.user)
    return render(request, 'translator/history.html', {'translations': translations})
