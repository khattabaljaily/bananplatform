"""Premium conversions run by the background worker (see apps/core/background.py)."""
import os

from django.core.files.base import ContentFile

from apps.core import background

from . import services
from .models import PDFCleanerJob


def _premium(job):
    job.input_file.open('rb')
    try:
        pdf_bytes = job.input_file.read()
    finally:
        job.input_file.close()
    result = services.premium_pdf_to_docx(pdf_bytes)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    base = os.path.splitext(os.path.basename(job.input_file.name))[0]
    job.output_docx.save(f'{base}_design.docx', ContentFile(result['docx_bytes']), save=False)
    job.output_pdf.save(f'{base}_preview.pdf', ContentFile(result['pdf_bytes']), save=False)
    return {'ok': True, 'fields': {'output_docx': job.output_docx.name, 'output_pdf': job.output_pdf.name,
                                   'extracted_chars': result['extracted_chars']}}


def run_clean(job_id):
    background.run(PDFCleanerJob, job_id, 'pdf_cleaner_premium', _premium, units=lambda job: job.page_count)
