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
from .models import CarComparison


@login_required
def compare_view(request):
    if request.method == 'POST':
        car_a = request.POST.get('car_a', '').strip()
        car_b = request.POST.get('car_b', '').strip()
        lang = request.LANGUAGE_CODE
        output_lang = lang if lang in ('ar', 'en') else 'ar'

        if not car_a or not car_b:
            return JsonResponse({'ok': False, 'error': _('Please enter both car names.')})

        if car_a.lower() == car_b.lower():
            return JsonResponse({'ok': False, 'error': _('Please enter two different cars.')})

        if len(car_a) > 100 or len(car_b) > 100:
            return JsonResponse({'ok': False, 'error': _('Car name is too long.')})

        from apps.credits.utils import check_and_deduct
        cr = check_and_deduct(request.user, 'car_compare')
        if not cr['ok']:
            from apps.credits.utils import credit_error_response
            return credit_error_response(cr)

        job = CarComparison.objects.create(
            user=request.user,
            car_a=car_a,
            car_b=car_b,
            output_lang=output_lang,
            status=CarComparison.STATUS_PENDING,
            credits_used=cr['cost'],
        )
        return JsonResponse({
            'ok': True,
            'pk': job.pk,
            'do_url': reverse('car_comparator:do_compare', args=[job.pk]),
            'result_url': reverse('car_comparator:result', args=[job.pk]),
        })

    recent = CarComparison.objects.filter(user=request.user)[:5]
    return render(request, 'car_comparator/compare.html', {'recent': recent})


@login_required
@require_POST
def do_compare(request, pk):
    job = get_object_or_404(CarComparison, pk=pk, user=request.user, status=CarComparison.STATUS_PENDING)

    with job_run(request.user, 'car_compare', paid=job.credits_used) as run:
        result = services.compare_cars(job.car_a, job.car_b, job.output_lang)
        if result['ok']:
            run.success()

    if result['ok']:
        job.result_text = result['content']
        job.status = CarComparison.STATUS_COMPLETE
        job.save(update_fields=['result_text', 'status'])
        try:
            ensure_images(job)            # looked up now, while the user waits for the result, so the report opens instantly
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Car image lookup failed')
        return JsonResponse({'ok': True})

    job.status = CarComparison.STATUS_FAILED
    job.save(update_fields=['status'])
    return JsonResponse({'ok': False, 'error': result['error']})


def ensure_images(job):
    """Find the two pictures once (AI-assisted name normalisation) and keep them on the job."""
    if job.images_fetched:
        return
    from apps.core.imagenames import resolve_both
    (job.image_a, job.image_a_approx), (job.image_b, job.image_b_approx) = resolve_both(
        services.resolve_car_image, job.car_a, job.car_b)
    job.images_fetched = True
    job.save(update_fields=['image_a', 'image_b', 'image_a_approx', 'image_b_approx', 'images_fetched'])


@login_required
def result_view(request, pk):
    if request.user.is_superuser:
        job = get_object_or_404(CarComparison, pk=pk)
    else:
        job = get_object_or_404(CarComparison, pk=pk, user=request.user)

    if job.status == CarComparison.STATUS_COMPLETE:
        ensure_images(job)

    return render(request, 'car_comparator/result.html', {
        'job': job,
        'car_a_image': job.image_a,
        'car_b_image': job.image_b,
        'car_a_approx': job.image_a_approx,
        'car_b_approx': job.image_b_approx,
    })


@login_required
def history_view(request):
    comparisons = CarComparison.objects.filter(user=request.user)
    return render(request, 'car_comparator/history.html', {'comparisons': comparisons})


@login_required
def clear_history_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': _('Method not allowed.')}, status=405)

    deleted_count, __ = CarComparison.objects.filter(user=request.user).delete()
    return JsonResponse({'ok': True, 'deleted': deleted_count})


@login_required
def pdf_view(request, pk):
    import markdown as md
    from weasyprint import HTML

    job = get_object_or_404(CarComparison, pk=pk, user=request.user, status=CarComparison.STATUS_COMPLETE)

    content_html = md.markdown(job.result_text, extensions=['tables', 'nl2br'])
    if job.output_lang == 'ar':
        content_html = re.sub(r'\s*\|[^<]+(?=</h[1-6]>)', '', content_html)

    ensure_images(job)

    context = {
        'lang': job.output_lang,
        'dir': 'rtl' if job.output_lang == 'ar' else 'ltr',
        'title': f'{job.car_a} vs {job.car_b}',
        'date': job.created_at.strftime('%Y-%m-%d'),
        'car_a': job.car_a,
        'car_b': job.car_b,
        'car_a_image': job.image_a,
        'car_b_image': job.image_b,
        'content': content_html,
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
    }
    html_str = render_to_string('car_comparator/pdf.html', context)
    pdf = HTML(string=html_str).write_pdf()

    filename = f"{job.car_a}_vs_{job.car_b}.pdf".replace(' ', '_')
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response
