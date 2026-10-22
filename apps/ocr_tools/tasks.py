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


def run_ocr(job_id):
    background.run(OCRJob, job_id, 'ocr_extract', _extract)
