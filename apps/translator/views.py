import logging
import os

from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core import jobs, textdoc
from apps.core.downloads import attachment
from apps.core.textdoc_docx import build_docx

from . import services
from .models import Translation
from .tasks import fail_if_stale, run_translation

logger = logging.getLogger(__name__)

MAX_FILE_MB       = 5
ALLOWED_EXTENSIONS = {'.pdf', '.docx'}
PASTED_FILENAME    = 'pasted_text.txt'     # stored name of pasted-text jobs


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
            filename = PASTED_FILENAME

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
            from apps.credits.utils import credit_error_response
            return credit_error_response(cr)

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
#  Step 2 — start the translation (background worker, or inline without one)
# ─────────────────────────────────────────────────────

def _status_payload(job):
    return {
        'ok':         job.status != Translation.STATUS_FAILED,
        'status':     job.status,
        'done':       not job.is_running,
        'error':      job.error_message or (_('Translation failed. Please try again.') if job.status == Translation.STATUS_FAILED else ''),
        'status_url': reverse('translator:status', args=[job.pk]),
        'result_url': reverse('translator:result', args=[job.pk]),
    }


@login_required
@require_POST
def do_translate(request, pk):
    """AJAX: start the AI translation of a pending job. The page then polls `status`."""
    job = get_object_or_404(Translation, pk=pk, user=request.user, status=Translation.STATUS_PENDING)
    # Atomic pending → processing, so a job can never be started twice.
    started = Translation.objects.filter(pk=job.pk, status=Translation.STATUS_PENDING).update(
        status=Translation.STATUS_PROCESSING, started_at=timezone.now())
    if not started:
        raise Http404
    jobs.enqueue(run_translation, job.pk)
    job.refresh_from_db()
    return JsonResponse(_status_payload(job))


@login_required
def status_view(request, pk):
    """AJAX: where a translation is at; polled by the page while the worker runs it."""
    job = get_object_or_404(Translation, pk=pk, user=request.user)
    fail_if_stale(job)
    return JsonResponse(_status_payload(job))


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
        'target_rtl':      job.target_lang == 'ar',
        'source_rtl':      job.source_lang == 'ar',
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
            build_docx(job.translated_text, job.target_lang == 'ar'),
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            f'{out_name}.docx',
        )

    if fmt == 'pdf':
        from weasyprint import HTML
        html_str = render_to_string('core/textdoc/pdf.html', {
            'title':    out_name,
            'lang':     job.target_lang,
            'rtl':      job.target_lang == 'ar',
            'blocks':   textdoc.parse(job.translated_text),
            'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
        })
        return attachment(HTML(string=html_str).write_pdf(), 'application/pdf', f'{out_name}.pdf')

    text = textdoc.plain_text(textdoc.parse(job.translated_text))
    # BOM so Windows Notepad and Excel open Arabic text as UTF-8.
    return attachment(('\ufeff' + text).encode('utf-8'), 'text/plain; charset=utf-8', f'{out_name}.txt')


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    translations = Translation.objects.filter(user=request.user)
    return render(request, 'translator/history.html', {'translations': translations})
