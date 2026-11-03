"""Translation work run by the background worker (see apps/core/background.py)."""

import json

from django.core.files.base import ContentFile

from apps.core import background

from . import services
from .models import Translation


def _translate(job):
    if job.quality == Translation.QUALITY_PREMIUM:
        job.source_file.open('rb')
        try:
            result = services.translate_premium(job.source_file.read(), job.source_lang, job.target_lang)
        finally:
            job.source_file.close()
        if not result['ok']:
            return {'ok': False, 'error': result['error']}
        job.output_pdf.save(f'translation_{job.pk}.pdf', ContentFile(result['pdf']), save=False)
        return {'ok': True, 'fields': {'translated_text': result['text'], 'output_pdf': job.output_pdf.name,
                                       'design': json.dumps(result['design'], ensure_ascii=False)}}

    translate = (services.translate_formatted if job.quality == Translation.QUALITY_FORMATTED
                 else services.translate_document)
    result = translate(job.original_text, job.source_lang, job.target_lang)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    fields = {'translated_text': result['content']}
    if job.quality == Translation.QUALITY_FORMATTED:          # the PDF is the deliverable: build it once, show and download the same file
        pdf = services.render_text_pdf(result['content'], job.target_lang, job.original_filename)
        job.output_pdf.save(f'translation_{job.pk}.pdf', ContentFile(pdf), save=False)
        fields['output_pdf'] = job.output_pdf.name
    return {'ok': True, 'fields': fields}


def _units(job):
    """The pages read: they bound the AI calls of the job (a job charged before page pricing: its text chunks)."""
    return max(job.page_count, 1 if job.quality == Translation.QUALITY_PREMIUM or not job.original_text
               else services.count_chunks(job.original_text))


def run_translation(job_id):
    background.run(Translation, job_id, lambda job: job.service_key, _translate, units=_units)
