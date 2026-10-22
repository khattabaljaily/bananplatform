"""CV analyses run by the background worker (see apps/core/background.py)."""

from apps.core import background

from . import services
from .models import CvAnalysis


def _analyze(job):
    result = services.analyze_cv(job.original_text, job.job_title, job.output_lang)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    return {'ok': True, 'fields': {'result_text': result['content']}}


def run_analysis(job_id):
    background.run(CvAnalysis, job_id, 'cv_analyze', _analyze)
