"""Translation work run by the background worker (or inline when no worker is configured; see apps/core/jobs.py)."""

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.credits.charging import job_run
from apps.credits.utils import refund_service

from . import services
from .models import Translation

logger = logging.getLogger(__name__)


def run_translation(job_id):
    job = Translation.objects.select_related('user').filter(pk=job_id, status=Translation.STATUS_PROCESSING).first()
    if job is None:                       # already finished, failed or given up on
        return
    try:
        with job_run(job.user, 'translate', paid=job.credits_used,
                     units=services.count_chunks(job.original_text)) as run:
            result = services.translate_document(job.original_text, job.source_lang, job.target_lang)
            if result['ok']:
                run.success()
    except Exception as exc:
        # job_run has refunded; record the failure, then let the worker log it
        _finish(job, Translation.STATUS_FAILED, error=str(exc) or exc.__class__.__name__)
        raise
    if result['ok']:
        _finish(job, Translation.STATUS_COMPLETE, text=result['content'])
    else:
        _finish(job, Translation.STATUS_FAILED, error=result['error'] or '')


def _finish(job, status, text='', error=''):
    # Only a job still marked processing is finished, so a job given up on as stale is never overwritten.
    Translation.objects.filter(pk=job.pk, status=Translation.STATUS_PROCESSING).update(
        status=status, translated_text=text, error_message=error)


def fail_if_stale(job):
    """A job processing for too long lost its worker: mark it failed and refund once. Returns True if it did."""
    limit = timezone.now() - timedelta(minutes=getattr(settings, 'JOB_STALE_MINUTES', 20))
    if job.status != Translation.STATUS_PROCESSING or not job.started_at or job.started_at > limit:
        return False
    updated = Translation.objects.filter(pk=job.pk, status=Translation.STATUS_PROCESSING).update(
        status=Translation.STATUS_FAILED, error_message='The translation took too long and was stopped.')
    if updated and job.credits_used:
        refund_service(job.user, 'translate', job.credits_used)
    if updated:
        logger.warning('Translation %s was stale and has been refunded', job.pk)
        job.refresh_from_db()
    return bool(updated)
