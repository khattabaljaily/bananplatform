import io
import logging
import os
import uuid

from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from apps.core import background, languages
from apps.core.downloads import attachment
from apps.credits import claude, docai_bridge

from . import services
from .models import Summary
from .tasks import run_summary

logger = logging.getLogger(__name__)

MAX_FILE_MB        = 5
ALLOWED_EXTENSIONS = {'.pdf', '.docx'}


# ─────────────────────────────────────────────────────
#  Step 1 — upload / paste & extract
# ─────────────────────────────────────────────────────

def _tiers():
    """The tiers on offer: key → {service, price}. The Claude tiers need ANTHROPIC_API_KEY."""
    from apps.credits.utils import get_service_cost
    tiers = {Summary.QUALITY_STANDARD: {'service': 'summarize', 'price': get_service_cost('summarize')}}
    if claude.is_enabled():
        tiers[Summary.QUALITY_FORMATTED] = {'service': 'summarize_pdf', 'price': get_service_cost('summarize_pdf')}
        tiers[Summary.QUALITY_PREMIUM] = {'service': 'summarize_premium', 'price': get_service_cost('summarize_premium')}
    return tiers


@login_required
def summarize_view(request):
    """GET: form.  POST (AJAX): extract the text and answer its price; POSTed again with `confirm` = that price,
    charge it and create the job."""
    if request.method == 'POST':
        input_type  = request.POST.get('input_type', 'file')
        length      = request.POST.get('length', 'medium')
        default_lang = languages.supported(request.LANGUAGE_CODE)
        output_lang = request.POST.get('output_lang', default_lang)

        quality = request.POST.get('quality', Summary.QUALITY_STANDARD)
        if quality not in _tiers():
            return JsonResponse({'ok': False, 'error': _('This summary option is not available.')})
        if length not in ('short', 'medium', 'detailed'):
            length = 'medium'
        output_lang = languages.supported(output_lang, default_lang)

        pdf_data = None                                   # a PDF is kept: the model reads the file itself
        # ── Paste mode ──────────────────────────────────────
        if input_type == 'paste':
            text = request.POST.get('paste_text', '').strip()
            if not text:
                return JsonResponse({'ok': False, 'error': _('Please enter text to summarize.')})
            if len(text) > 20_000:
                return JsonResponse({'ok': False, 'error': _('Text is too long. Maximum is 20,000 characters.')})
            filename = 'pasted_text.txt'
            size = docai_bridge.size_of_text(text)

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
                    data = pdf_data = file.read()
                    size = docai_bridge.size_of_pdf(data)
                    if size['pages_total'] > docai_bridge.MAX_PAGES:
                        return JsonResponse({'ok': False, 'error': _(
                            'This service reads up to %(n)s pages per file. Please split the document.') % {'n': docai_bridge.MAX_PAGES}})
                    text = services.extract_text_from_pdf(io.BytesIO(data))
                else:
                    text = services.extract_text_from_docx(file)
                    size = docai_bridge.size_of_text(text)
                    if size['pages'] > docai_bridge.MAX_PAGES:
                        return JsonResponse({'ok': False, 'error': _(
                            'This service reads up to %(n)s pages per file. Please split the document.') % {'n': docai_bridge.MAX_PAGES}})
            except Exception:
                logger.exception('Text extraction failed')
                return JsonResponse({'ok': False, 'error': _('Could not read the file. Please make sure it is not corrupted.')})

            if not text.strip():
                return JsonResponse({'ok': False, 'error': _('The file appears to be empty or contains only images.')})

            filename = file.name

        # ── The price of this document first; charged once the customer confirms it ──
        cr, answer = docai_bridge.charge_or_quote(request, _tiers()[quality]['service'], size)
        if answer is not None:
            return answer

        job = Summary(
            user              = request.user,
            original_filename = filename,
            original_text     = text,
            length            = length,
            output_lang       = output_lang,
            quality           = quality,
            status            = Summary.STATUS_PENDING,
            credits_used      = cr['cost'],
        )
        if pdf_data is not None:
            job.source_file.save(f'{uuid.uuid4().hex}.pdf', ContentFile(pdf_data), save=False)
        job.save()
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
        'tiers':          _tiers(),
    })


# ─────────────────────────────────────────────────────
#  Step 2 — run DeepSeek summarization
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_summarize(request, pk):
    """AJAX: start the job in the background worker. The page then polls `status`."""
    return background.start(request, Summary, pk, run_summary, 'summarizer:status', 'summarizer:result')


@login_required
def status_view(request, pk):
    """AJAX: where the job is at; polled by the page while the worker runs it."""
    return background.status_view(request, Summary, pk, lambda job: job.service_key, 'summarizer:status', 'summarizer:result')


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
        return attachment(services.build_word(job) if job.quality != Summary.QUALITY_STANDARD else services.build_docx(job.summary_text),
                          'application/vnd.openxmlformats-officedocument.wordprocessingml.document', f'{out_name}.docx')

    response = HttpResponse(job.summary_text, content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{out_name}.txt"'
    return response


def _stored_pdf(job):
    job.output_pdf.open('rb')
    try:
        return job.output_pdf.read()
    finally:
        job.output_pdf.close()


@login_required
def pdf_view(request, pk):
    """Download the PDF: the stored one (formatted / premium), or the clean report made on the spot (standard)."""
    job = get_object_or_404(Summary, pk=pk, user=request.user, status=Summary.STATUS_COMPLETE)
    base = os.path.splitext(job.original_filename)[0]
    pdf = _stored_pdf(job) if job.output_pdf else services.render_formatted_pdf(job)
    return attachment(pdf, 'application/pdf', f'{base}_summary.pdf')


@login_required
@xframe_options_sameorigin
def preview_view(request, pk):
    """The stored PDF shown inline (embedded in the result page)."""
    job = get_object_or_404(Summary, pk=pk, status=Summary.STATUS_COMPLETE)
    if job.user_id != request.user.id and not request.user.is_superuser:
        raise Http404
    if not job.output_pdf:
        raise Http404
    response = HttpResponse(_stored_pdf(job), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="summary.pdf"'
    return response


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    summaries = Summary.objects.filter(user=request.user)
    return render(request, 'summarizer/history.html', {'summaries': summaries})
