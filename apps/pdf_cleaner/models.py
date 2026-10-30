from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.uploads import display_name


class PDFCleanerJob(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'     # premium: queued or running in the background worker
    STATUS_COMPLETE = 'complete'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending')),
        (STATUS_PROCESSING, _('Processing')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED, _('Failed')),
    ]

    QUALITY_STANDARD = 'standard'        # text extraction into a clean Word file
    QUALITY_PREMIUM  = 'premium'         # every page rebuilt by Claude Opus: Word in the PDF's design
    QUALITY_CHOICES = [
        (QUALITY_STANDARD, _('Standard')),
        (QUALITY_PREMIUM,  _('Premium')),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pdf_cleaner_jobs')
    input_file = models.FileField(upload_to='pdf_cleaner/inputs/%Y/%m/%d/')
    output_docx = models.FileField(upload_to='pdf_cleaner/outputs/%Y/%m/%d/', blank=True)
    quality = models.CharField(max_length=10, choices=QUALITY_CHOICES, default=QUALITY_STANDARD)
    page_count = models.PositiveSmallIntegerField(default=0)
    output_pdf = models.FileField(upload_to='pdf_cleaner/previews/%Y/%m/%d/', blank=True)   # premium: the rebuilt PDF shown as the preview
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    started_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    extracted_chars = models.PositiveIntegerField(default=0)
    credits_used = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'PDF Cleaner #{self.pk} ({self.user})'

    @property
    def service_key(self):
        return 'pdf_cleaner_premium' if self.quality == self.QUALITY_PREMIUM else 'pdf_to_word_cleaner'

    @property
    def stale_minutes(self):
        """Premium pages are built by a slow, thorough model: the platform default (20 min) is too short for them."""
        return 45 if self.quality == self.QUALITY_PREMIUM else None

    @property
    def has_pdf(self):
        return bool(self.output_pdf)

    @property
    def is_running(self):
        return self.status in (self.STATUS_PENDING, self.STATUS_PROCESSING)

    @property
    def display_name(self):
        return display_name(self.input_file.name)
