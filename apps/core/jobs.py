"""
Background jobs for long AI work (RQ on Redis).

    from apps.core import jobs
    jobs.enqueue(run_translation, job.pk)

With settings.RQ_REDIS_URL set, the call is queued and a worker runs it
(`manage.py run_jobs`). Without it, or when Redis cannot be reached, the call runs
right away in the request, as before: the site keeps working without a worker,
just with long requests again.
"""

import logging

from django.conf import settings

logger = logging.getLogger(__name__)

QUEUE_NAME = 'default'
JOB_TIMEOUT = 15 * 60          # seconds a single job may run
RESULT_TTL = 60 * 60           # keep RQ's own bookkeeping for an hour; our models hold the real result


def enabled() -> bool:
    return bool(getattr(settings, 'RQ_REDIS_URL', ''))


def connection():
    from redis import Redis
    return Redis.from_url(settings.RQ_REDIS_URL)


def queue():
    from rq import Queue
    return Queue(QUEUE_NAME, connection=connection(), default_timeout=JOB_TIMEOUT)


def enqueue(func, *args) -> bool:
    """Queue func(*args) for a worker. Returns True when queued, False when it already ran inline."""
    if enabled():
        try:
            queue().enqueue(func, *args, result_ttl=RESULT_TTL, failure_ttl=24 * 60 * 60)
            return True
        except Exception:
            logger.exception('Could not queue %s; running it now instead', getattr(func, '__name__', func))
    func(*args)
    return False
