import logging
import os
import re

from apps.core import branding
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core import background

from apps.core import languages

from . import services
from .models import CvAnalysis
from .tasks import run_analysis

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────
#  Step 1 — upload form
# ─────────────────────────────────────────────────────

@login_required
def analyze_view(request):
    if request.method == 'POST':
        job_title = request.POST.get('job_title', '').strip()
        file_obj  = request.FILES.get('cv_file')
        pasted    = request.POST.get('pasted_text', '').strip()

        if not file_obj and not pasted:
            return JsonResponse({'ok': False, 'error': _('Please upload a file or paste your CV text.')})

        # Extract text
        if file_obj:
            fname = file_obj.name
            ext   = os.path.splitext(fname)[1].lower()
            try:
                if ext == '.pdf':
                    cv_text = services.extract_text_from_pdf(file_obj)
                elif ext in ('.docx', '.doc'):
                    cv_text = services.extract_text_from_docx(file_obj)
                else:
                    return JsonResponse({'ok': False, 'error': _('Unsupported file type. Please upload PDF or DOCX.')})
            except Exception:
                return JsonResponse({'ok': False, 'error': _('Could not read the file. Please try again.')})
        else:
            fname   = 'pasted_cv.txt'
            cv_text = pasted

        if len(cv_text.strip()) < 50:
            return JsonResponse({'ok': False, 'error': _('CV text is too short. Please provide more content.')})
        output_lang = languages.supported(request.POST.get('output_lang', ''), languages.supported(request.LANGUAGE_CODE))

        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'cv_analyze')
        if not cr['ok']:
            from apps.credits.utils import credit_error_response
            return credit_error_response(cr)

        job = CvAnalysis.objects.create(
            user              = request.user,
            original_filename = fname,
            original_text     = cv_text,
            job_title         = job_title,
            output_lang       = output_lang,
            status            = CvAnalysis.STATUS_PENDING,
            credits_used      = cr['cost'],
        )
        return JsonResponse({
            'ok':         True,
            'pk':         job.pk,
            'do_url':     reverse('cv_analyzer:do_analyze', args=[job.pk]),
            'result_url': reverse('cv_analyzer:result',     args=[job.pk]),
        })

    recent = CvAnalysis.objects.filter(user=request.user)[:5]
    return render(request, 'cv_analyzer/analyze.html', {'recent': recent})


# ─────────────────────────────────────────────────────
#  Step 2 — run AI analysis
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_analyze(request, pk):
    """AJAX: start the job in the background worker. The page then polls `status`."""
    return background.start(request, CvAnalysis, pk, run_analysis, 'cv_analyzer:status', 'cv_analyzer:result')


@login_required
def status_view(request, pk):
    """AJAX: where the job is at; polled by the page while the worker runs it."""
    return background.status_view(request, CvAnalysis, pk, 'cv_analyze', 'cv_analyzer:status', 'cv_analyzer:result')


# ─────────────────────────────────────────────────────
#  Result page
# ─────────────────────────────────────────────────────

@login_required
def result_view(request, pk):
    import markdown as md
    if request.user.is_superuser:
        job = get_object_or_404(CvAnalysis, pk=pk)
    else:
        job = get_object_or_404(CvAnalysis, pk=pk, user=request.user)
    score = '—'
    result_html = ''
    if job.result_text:
        m = re.search(r'\*\*\s*(\d+)\s*/\s*10\s*\*\*', job.result_text)
        if m:
            score = m.group(1)
        result_html = md.markdown(job.result_text, extensions=['tables', 'nl2br'])
        if job.output_lang != 'en':
            result_html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', result_html)
    return render(request, 'cv_analyzer/result.html', {'job': job, 'score': score, 'result_html': result_html})


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    analyses = CvAnalysis.objects.filter(user=request.user)
    return render(request, 'cv_analyzer/history.html', {'analyses': analyses})


# ─────────────────────────────────────────────────────
#  PDF download
# ─────────────────────────────────────────────────────

@login_required
def pdf_view(request, pk):
    import markdown as md
    from weasyprint import HTML

    job = get_object_or_404(CvAnalysis, pk=pk, user=request.user,
                            status=CvAnalysis.STATUS_COMPLETE)

    content_html = md.markdown(job.result_text, extensions=['tables', 'nl2br'])
    if job.output_lang != 'en':
        content_html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', content_html)

    fname_base = os.path.splitext(job.original_filename)[0]
    title      = fname_base if job.original_filename != 'pasted_cv.txt' else _('CV Analysis')
    if job.job_title:
        title = f'{title} — {job.job_title}'

    ctx = {
        'lang':     job.output_lang,
        'dir':      languages.direction(job.output_lang),
        'title':    title,
        'date':     job.created_at.strftime('%Y-%m-%d'),
        'content':  content_html,
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
        **branding.document_brand(job.user, job.output_lang),
    }
    html_str = render_to_string('cv_analyzer/pdf.html', ctx)
    pdf      = HTML(string=html_str).write_pdf()

    fname    = f"cv_analysis_{fname_base}.pdf".replace(' ', '_')
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{fname}"'
    return response
