"""Summaries run by the background worker (see apps/core/background.py)."""

from apps.core import background

from . import services
from .models import Summary


def _summarize(job):
    result = services.summarize_document(job.original_text, job.length, job.output_lang)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    return {'ok': True, 'fields': {'summary_text': result['content']}}


def run_summary(job_id):
    background.run(Summary, job_id, 'summarize', _summarize)
