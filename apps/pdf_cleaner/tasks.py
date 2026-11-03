"""PDF to Word conversions run by the background worker (see apps/core/background.py)."""
import os

from django.core.files.base import ContentFile

from apps.core import background

from . import services
from .models import PDFCleanerJob


def _standard(job, pdf_bytes):
    result = services.clean_pdf_to_docx(pdf_bytes)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    base = os.path.splitext(os.path.basename(job.input_file.name))[0]
    job.output_docx.save(f'{base}_cleaned.docx', ContentFile(result['docx_bytes']), save=False)
    return {'ok': True, 'fields': {'output_docx': job.output_docx.name, 'extracted_chars': result['extracted_chars']}}


def _convert(job):
    job.input_file.open('rb')
    try:
        pdf_bytes = job.input_file.read()
    finally:
        job.input_file.close()
    if job.quality != PDFCleanerJob.QUALITY_PREMIUM:
        return _standard(job, pdf_bytes)
    result = services.premium_pdf_to_docx(pdf_bytes)
    if not result['ok']:
        return {'ok': False, 'error': result['error']}
    base = os.path.splitext(os.path.basename(job.input_file.name))[0]
    job.output_docx.save(f'{base}_design.docx', ContentFile(result['docx_bytes']), save=False)
    job.output_pdf.save(f'{base}_preview.pdf', ContentFile(result['pdf_bytes']), save=False)
    return {'ok': True, 'fields': {'output_docx': job.output_docx.name, 'output_pdf': job.output_pdf.name,
                                   'extracted_chars': result['extracted_chars']}}


def run_clean(job_id):
    """Both options run in the worker: Claude reads every page, which takes a while. The pages read bound its calls."""
    background.run(PDFCleanerJob, job_id, lambda job: job.service_key, _convert, units=lambda job: max(job.page_count, 1))
