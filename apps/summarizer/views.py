import logging
import os
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import services
from .models import Summary

logger = logging.getLogger(__name__)

MAX_FILE_MB        = 5
ALLOWED_EXTENSIONS = {'.pdf', '.docx'}


# ─────────────────────────────────────────────────────
#  Step 1 — upload / paste & extract
# ─────────────────────────────────────────────────────

@login_required
def summarize_view(request):
    """GET: form.  POST (AJAX): extract text, deduct credits, create job."""
    if request.method == 'POST':
        input_type  = request.POST.get('input_type', 'file')
        length      = request.POST.get('length', 'medium')
        output_lang = request.POST.get('output_lang', 'ar')

        if length not in ('short', 'medium', 'detailed'):
            length = 'medium'
        if output_lang not in ('ar', 'en'):
            output_lang = 'ar'

        # ── Paste mode ──────────────────────────────────────
        if input_type == 'paste':
            text = request.POST.get('paste_text', '').strip()
            if not text:
                return JsonResponse({'ok': False, 'error': _('Please enter text to summarize.')})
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
                text = services.extract_text_from_pdf(file) if ext == '.pdf' else services.extract_text_from_docx(file)
            except Exception:
                logger.exception('Text extraction failed')
                return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})

            if not text.strip():
                return JsonResponse({'ok': False, 'error': _('The file appears to be empty or contains only images.')})

            filename = file.name

        # ── Credits ─────────────────────────────────────────
        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'summarize')
        if not cr['ok']:
            return JsonResponse({
                'ok':         False,
                'error_code': 'insufficient_credits',
                'cost':       cr['cost'],
                'balance':    cr['balance'],
            }, status=402)

        job = Summary.objects.create(
            user              = request.user,
            original_filename = filename,
            original_text     = text,
            length            = length,
            output_lang       = output_lang,
            status            = Summary.STATUS_PENDING,
            credits_used      = cr['cost'],
        )
        return JsonResponse({
            'ok':        True,
            'pk':        job.pk,
            'do_url':    reverse('summarizer:do_summarize', args=[job.pk]),
            'result_url': reverse('summarizer:result', args=[job.pk]),
        })

    recent = Summary.objects.filter(user=request.user)[:5]
    return render(request, 'summarizer/summarize.html', {
        'recent':        recent,
        'length_choices': Summary.LENGTH_CHOICES,
    })


# ─────────────────────────────────────────────────────
#  Step 2 — run DeepSeek summarization
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_summarize(request, pk):
    job = get_object_or_404(Summary, pk=pk, user=request.user, status=Summary.STATUS_PENDING)

    with job_run(request.user, 'summarize', paid=job.credits_used) as run:
        result = services.summarize_document(job.original_text, job.length, job.output_lang)
        if result['ok']:
            run.success()

    if result['ok']:
        job.summary_text = result['content']
        job.status       = Summary.STATUS_COMPLETE
        job.save(update_fields=['summary_text', 'status'])
        return JsonResponse({'ok': True})
    else:
        job.status = Summary.STATUS_FAILED
        job.save(update_fields=['status'])
        return JsonResponse({'ok': False, 'error': result['error']})


# ─────────────────────────────────────────────────────
#  Result page
# ─────────────────────────────────────────────────────

@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(Summary, pk=pk)
    else:
        job = get_object_or_404(Summary, pk=pk, user=request.user)
    return render(request, 'summarizer/result.html', {'job': job})


# ─────────────────────────────────────────────────────
#  Download
# ─────────────────────────────────────────────────────

@login_required
def download_view(request, pk, fmt):
    job      = get_object_or_404(Summary, pk=pk, user=request.user, status=Summary.STATUS_COMPLETE)
    base     = os.path.splitext(job.original_filename)[0]
    out_name = f'{base}_summary'

    if fmt == 'docx':
        content  = services.build_docx(job.summary_text)
        response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        response['Content-Disposition'] = f'attachment; filename="{out_name}.docx"'
        return response

    response = HttpResponse(job.summary_text, content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{out_name}.txt"'
    return response


@login_required
def pdf_view(request, pk):
    import markdown as md
    from django.template.loader import render_to_string
    from weasyprint import HTML

    job = get_object_or_404(Summary, pk=pk, user=request.user,
                            status=Summary.STATUS_COMPLETE)

    content_html = md.markdown(
        job.summary_text,
        extensions=['tables', 'nl2br'],
    )
    if job.output_lang == 'ar':
        content_html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', content_html)
    base = os.path.splitext(job.original_filename)[0]
    ctx  = {
        'lang':     job.output_lang,
        'dir':      'rtl' if job.output_lang == 'ar' else 'ltr',
        'title':    base if job.original_filename != 'pasted_text.txt' else 'Summary',
        'date':     job.created_at.strftime('%Y-%m-%d'),
        'content':  content_html,
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
    }
    html_str = render_to_string('summarizer/pdf.html', ctx)
    pdf      = HTML(string=html_str).write_pdf()

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{base}_summary.pdf"'
    return response


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    summaries = Summary.objects.filter(user=request.user)
    return render(request, 'summarizer/history.html', {'summaries': summaries})
