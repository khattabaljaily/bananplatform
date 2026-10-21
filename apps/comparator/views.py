import logging
import os
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from apps.credits.charging import job_run
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import services
from .models import Comparison

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────
#  Step 1 — submit devices
# ─────────────────────────────────────────────────────

@login_required
def compare_view(request):
    """GET: form.  POST (AJAX): validate, deduct credits, create job."""
    if request.method == 'POST':
        device_a    = request.POST.get('device_a', '').strip()
        device_b    = request.POST.get('device_b', '').strip()
        lang        = request.LANGUAGE_CODE
        output_lang = lang if lang in ('ar', 'en') else 'ar'

        if not device_a or not device_b:
            return JsonResponse({'ok': False, 'error': _('Please enter both device names.')})

        if device_a.lower() == device_b.lower():
            return JsonResponse({'ok': False, 'error': _('Please enter two different devices.')})

        if len(device_a) > 100 or len(device_b) > 100:
            return JsonResponse({'ok': False, 'error': _('Device name is too long.')})

        # Credits
        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'compare')
        if not cr['ok']:
            return JsonResponse({
                'ok':         False,
                'error_code': 'insufficient_credits',
                'cost':       cr['cost'],
                'balance':    cr['balance'],
            }, status=402)

        job = Comparison.objects.create(
            user        = request.user,
            device_a    = device_a,
            device_b    = device_b,
            output_lang = output_lang,
            status      = Comparison.STATUS_PENDING,
            credits_used = cr['cost'],
        )
        return JsonResponse({
            'ok':         True,
            'pk':         job.pk,
            'do_url':     reverse('comparator:do_compare', args=[job.pk]),
            'result_url': reverse('comparator:result',    args=[job.pk]),
        })

    recent = Comparison.objects.filter(user=request.user)[:5]
    return render(request, 'comparator/compare.html', {'recent': recent})


# ─────────────────────────────────────────────────────
#  Step 2 — run AI comparison
# ─────────────────────────────────────────────────────

@login_required
@require_POST
def do_compare(request, pk):
    job = get_object_or_404(Comparison, pk=pk, user=request.user, status=Comparison.STATUS_PENDING)

    with job_run(request.user, 'compare', paid=job.credits_used) as run:
        result = services.compare_devices(job.device_a, job.device_b, job.output_lang)
        if result['ok']:
            run.success()

    if result['ok']:
        job.result_text = result['content']
        job.status      = Comparison.STATUS_COMPLETE
        job.save(update_fields=['result_text', 'status'])
        return JsonResponse({'ok': True})
    else:
        job.status = Comparison.STATUS_FAILED
        job.save(update_fields=['status'])
        return JsonResponse({'ok': False, 'error': result['error']})


# ─────────────────────────────────────────────────────
#  Result page
# ─────────────────────────────────────────────────────

@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(Comparison, pk=pk)
    else:
        job = get_object_or_404(Comparison, pk=pk, user=request.user)

    device_a_image = services.get_device_image_url(job.device_a)
    device_b_image = services.get_device_image_url(job.device_b)

    return render(request, 'comparator/result.html', {
        'job': job,
        'device_a_image': device_a_image,
        'device_b_image': device_b_image,
    })


# ─────────────────────────────────────────────────────
#  History
# ─────────────────────────────────────────────────────

@login_required
def history_view(request):
    comparisons = Comparison.objects.filter(user=request.user)
    return render(request, 'comparator/history.html', {'comparisons': comparisons})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    deleted_count, __ = Comparison.objects.filter(user=request.user).delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})


# ─────────────────────────────────────────────────────
#  PDF download (server-side via WeasyPrint)
# ─────────────────────────────────────────────────────

@login_required
def pdf_view(request, pk):
    import markdown as md
    from weasyprint import HTML

    job = get_object_or_404(Comparison, pk=pk, user=request.user,
                            status=Comparison.STATUS_COMPLETE)

    content_html = md.markdown(
        job.result_text,
        extensions=['tables', 'nl2br'],
    )
    if job.output_lang == 'ar':
        content_html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', content_html)

    device_a_image = services.get_device_image_url(job.device_a)
    device_b_image = services.get_device_image_url(job.device_b)

    ctx = {
        'lang':     job.output_lang,
        'dir':      'rtl' if job.output_lang == 'ar' else 'ltr',
        'title':    f'{job.device_a} vs {job.device_b}',
        'date':     job.created_at.strftime('%Y-%m-%d'),
        'device_a': job.device_a,
        'device_b': job.device_b,
        'device_a_image': device_a_image,
        'device_b_image': device_b_image,
        'content':  content_html,
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
    }
    html_str = render_to_string('comparator/pdf.html', ctx)
    pdf      = HTML(string=html_str).write_pdf()

    fname    = f"{job.device_a}_vs_{job.device_b}.pdf".replace(' ', '_')
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{fname}"'
    return response
