"""OCR run by the background worker (see apps/core/background.py)."""

import os

from django.core.files.base import ContentFile

from apps.core import background

from . import services
from .models import OCRJob


def _extract(job):
    with job.input_file.open('rb') as f:
        file_bytes = f.read()
    result = services.extract_text_from_document(os.path.basename(job.input_file.name), file_bytes, job.language_hint)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    text = result['text']
    txt_name = job.output_txt.storage.save(
        job.output_txt.field.generate_filename(job, f'ocr_{job.pk}.txt'), ContentFile(text.encode('utf-8')))
    return {'ok': True, 'fields': {'extracted_text': text, 'output_txt': txt_name}}


def _units(job):
    """The pages read (at most docai_bridge.MAX_PAGES): they bound the AI calls of the job."""
    from apps.credits import docai_bridge
    if not job.input_file.name.lower().endswith('.pdf'):
        return 1
    with job.input_file.open('rb') as f:
        return min(max(docai_bridge.pdf_pages(f.read()), 1), docai_bridge.MAX_PAGES)


def run_ocr(job_id):
    background.run(OCRJob, job_id, 'ocr_extract', _extract, units=_units)
