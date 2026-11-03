"""
Uploaded documents are kept for settings.DOCUMENT_RETENTION_DAYS (7) days, then deleted.

- Jobs of the document tools (translations, summaries, CV analyses, OCR, PDF to Word) are
  deleted with their files: the record itself holds the document's text.
- CV builder source uploads lose the file and its raw text; the resume data taken from
  them stays with the user's resume.
- Any file still left in the upload folders after the retention period is removed too
  (for example from history that was cleared before files were deleted with it).

Resumes, resume photos and contracts are the user's own work and stay until they delete them.
"""

import logging
import os
import threading
import time
from datetime import timedelta

from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections
from django.utils import timezone

logger = logging.getLogger(__name__)

# (app_label.Model, file fields deleted with the record)
JOB_MODELS = (
    ('translator.Translation', ('source_file', 'output_pdf')),
    ('summarizer.Summary', ('source_file', 'output_pdf')),
    ('cv_analyzer.CvAnalysis', ()),
    ('ocr_tools.OCRJob', ('input_file', 'output_txt')),
    ('pdf_cleaner.PDFCleanerJob', ('input_file', 'output_docx', 'output_pdf')),
)

# Folders under MEDIA_ROOT that only ever hold uploaded documents or results made from them.
UPLOAD_DIRS = ('summarizer_inputs', 'summarizer_outputs', 'translator_inputs', 'translator_outputs', 'ocr_inputs', 'ocr_outputs', 'pdf_cleaner', 'cv_sources')


def retention_days():
    return getattr(settings, 'DOCUMENT_RETENTION_DAYS', 7)


def delete_files(instance, field_names):
    """Delete the stored files of a record (Django leaves them on disk when the record is deleted)."""
    for name in field_names:
        f = getattr(instance, name, None)
        if f and f.name:
            try:
                f.storage.delete(f.name)
            except Exception:
                logger.warning('Could not delete %s', f.name, exc_info=True)


def purge_documents(days=None, dry_run=False):
    """Delete everything older than the retention period. Returns {what: count}."""
    days = retention_days() if days is None else days
    cutoff = timezone.now() - timedelta(days=days)
    counts = {}

    for label, file_fields in JOB_MODELS:
        model = apps.get_model(label)
        qs = model.objects.filter(created_at__lt=cutoff)
        counts[label] = qs.count()
        if dry_run:
            continue
        for job in qs.iterator():
            delete_files(job, file_fields)
            job.delete()

    SourceDocument = apps.get_model('cv_builder.SourceDocument')
    sources = SourceDocument.objects.filter(created_at__lt=cutoff, file_deleted_at__isnull=True)
    counts['cv_builder.SourceDocument'] = sources.count()
    if not dry_run:
        for doc in sources.iterator():
            doc.purge_file()

    counts['leftover files'] = _sweep_upload_dirs(cutoff.timestamp(), dry_run)
    return counts


def _sweep_upload_dirs(cutoff_ts, dry_run):
    removed = 0
    root = str(settings.MEDIA_ROOT)
    for folder in UPLOAD_DIRS:
        base = os.path.join(root, folder)
        for dirpath, _dirs, files in os.walk(base, topdown=False):
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    if os.path.getmtime(path) < cutoff_ts:
                        removed += 1
                        if not dry_run:
                            os.remove(path)
                except OSError:
                    continue
            if not dry_run and dirpath != base:
                try:
                    os.rmdir(dirpath)          # only succeeds when the folder is now empty
                except OSError:
                    pass
    return removed


# ── Running it automatically ───────────────────────────────────────────────
_RUN_EVERY = 60 * 60          # seconds
_last_run = 0.0


def maybe_purge_in_background():
    """At most about once an hour, purge in a background thread. Called on each request,
    so retention holds even if no scheduled job (cron) is set up on the server."""
    global _last_run
    now = time.monotonic()
    if now - _last_run < _RUN_EVERY:
        return
    _last_run = now
    if not cache.add('core:purge_documents', 1, _RUN_EVERY):   # another worker ran it recently
        return

    def run():
        try:
            counts = purge_documents()
            if any(counts.values()):
                logger.info('Document retention purge: %s', counts)
        except Exception:
            logger.exception('Document retention purge failed')
        finally:
            close_old_connections()

    threading.Thread(target=run, name='purge-documents', daemon=True).start()
