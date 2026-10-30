"""Summaries run by the background worker (see apps/core/background.py)."""
import json

from django.core.files.base import ContentFile

from apps.core import background

from . import services
from .models import Summary


def _summarize(job):
    quality = job.quality
    if quality == Summary.QUALITY_STANDARD:
        result = services.summarize_document(job.original_text, job.length, job.output_lang)
    else:
        result = services.summarize_with_claude(job.original_text, job.length, job.output_lang,
                                                premium=quality == Summary.QUALITY_PREMIUM)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    fields = {'summary_text': result['content']}
    if quality != Summary.QUALITY_STANDARD:
        job.summary_text = result['content']
        if quality == Summary.QUALITY_PREMIUM:            # designed page: the PDF and the Word copy come from the same design
            design = services.premium_design(job)
            pdf = services.render_premium_pdf(design)
            fields['design'] = json.dumps(design, ensure_ascii=False)
        else:
            pdf = services.render_formatted_pdf(job)
        job.output_pdf.save(f'summary_{job.pk}.pdf', ContentFile(pdf), save=False)
        fields['output_pdf'] = job.output_pdf.name
    return {'ok': True, 'fields': fields}


def run_summary(job_id):
    background.run(Summary, job_id, lambda job: job.service_key, _summarize)
