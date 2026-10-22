"""Translation work run by the background worker (see apps/core/background.py)."""

from apps.core import background

from . import services
from .models import Translation


def _translate(job):
    result = services.translate_document(job.original_text, job.source_lang, job.target_lang)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    return {'ok': True, 'fields': {'translated_text': result['content']}}


def run_translation(job_id):
    background.run(Translation, job_id, 'translate', _translate,
                   units=lambda job: services.count_chunks(job.original_text))
