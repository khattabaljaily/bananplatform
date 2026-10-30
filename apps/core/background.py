"""
Charged AI jobs that run in the background worker (see apps/core/jobs.py for the queue).

A job model needs: user, status ('pending' → 'processing' → 'complete' | 'failed'),
credits_used, error_message and started_at. The flow:

    view (step 1)   charges, creates the job as 'pending'
    start()         atomically moves it to 'processing' and queues the app's task
    the task        calls run(): the work runs under job_run, so a failure refunds
    status_view()   polled by the page; a job stuck in 'processing' is failed and refunded

Every write that finishes a job requires it to still be 'processing', so a job is never
run twice, finished twice, or refunded twice.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.credits.charging import job_run
from apps.credits.utils import refund_service

from . import jobs

logger = logging.getLogger(__name__)

PENDING, PROCESSING, COMPLETE, FAILED = 'pending', 'processing', 'complete', 'failed'


def is_running(job):
    return job.status in (PENDING, PROCESSING)


# ── In the web request ─────────────────────────────────────────────────────
def start(request, model, pk, task, status_url_name, result_url_name):
    """POST handler body: start the owner's pending job. Returns the first status payload."""
    get_object_or_404(model, pk=pk, user=request.user, status=PENDING)
    started = model.objects.filter(pk=pk, status=PENDING).update(status=PROCESSING, started_at=timezone.now())
    if not started:
        raise Http404
    jobs.enqueue(task, pk)
    return JsonResponse(payload(model.objects.get(pk=pk), status_url_name, result_url_name))


def status_view(request, model, pk, service_key, status_url_name, result_url_name):
    """GET handler body: where the owner's job is at (polled by the page)."""
    job = get_object_or_404(model, pk=pk, user=request.user)
    fail_if_stale(model, job, service_key)
    return JsonResponse(payload(job, status_url_name, result_url_name))


def payload(job, status_url_name, result_url_name):
    failed = job.status == FAILED
    return {
        'ok':         not failed,
        'status':     job.status,
        'done':       not is_running(job),
        'error':      (job.error_message or _('Something went wrong. Please try again.')) if failed else '',
        'status_url': reverse(status_url_name, args=[job.pk]),
        'result_url': reverse(result_url_name, args=[job.pk]),
    }


def _key(service_key, job):
    """A job type with several priced services passes a function of the job instead of a fixed key."""
    return service_key(job) if callable(service_key) else service_key


def fail_if_stale(model, job, service_key):
    """A job processing longer than JOB_STALE_MINUTES lost its worker: fail it and refund once."""
    limit = timezone.now() - timedelta(minutes=getattr(job, 'stale_minutes', None) or getattr(settings, 'JOB_STALE_MINUTES', 20))
    if job.status != PROCESSING or not job.started_at or job.started_at > limit:
        return False
    updated = model.objects.filter(pk=job.pk, status=PROCESSING).update(
        status=FAILED, error_message=_('This took too long and was stopped. Your balance has been refunded.'))
    if updated:
        if job.credits_used:
            refund_service(job.user, _key(service_key, job), job.credits_used)
        logger.warning('%s %s was stale and has been refunded', model.__name__, job.pk)
        job.refresh_from_db()
    return bool(updated)


# ── In the worker ──────────────────────────────────────────────────────────
def run(model, pk, service_key, work, units=None):
    """
    Run `work(job)` for a processing job. `work` returns {'ok': True, 'fields': {...}} with the
    model fields to save, or {'ok': False, 'error': '...'}. Failures (and exceptions) are refunded.
    """
    job = model.objects.select_related('user').filter(pk=pk, status=PROCESSING).first()
    if job is None:                         # finished, failed or given up on already
        return
    try:
        with job_run(job.user, _key(service_key, job), paid=job.credits_used, units=units(job) if units else 1) as charge:
            outcome = work(job)
            if outcome['ok']:
                charge.success()
    except Exception as exc:
        finish(model, pk, FAILED, error_message=str(exc) or exc.__class__.__name__)
        raise
    if outcome['ok']:
        finish(model, pk, COMPLETE, error_message='', **outcome.get('fields', {}))
    else:
        finish(model, pk, FAILED, error_message=outcome.get('error') or '')


def finish(model, pk, status, **fields):
    return model.objects.filter(pk=pk, status=PROCESSING).update(status=status, **fields)
