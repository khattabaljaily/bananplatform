from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.uploads import display_name


class OCRJob(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'     # queued or running in the background worker
    STATUS_COMPLETE = 'complete'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending')),
        (STATUS_PROCESSING, _('Processing')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED, _('Failed')),
    ]

    LANG_AUTO = 'auto'
    LANG_AR = 'ar'
    LANG_EN = 'en'
    LANG_CHOICES = [
        (LANG_AUTO, _('Auto detect')),
        (LANG_AR, _('Arabic')),
        (LANG_EN, _('English')),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ocr_jobs')
    input_file = models.FileField(upload_to='ocr_inputs/%Y/%m/%d/')
    language_hint = models.CharField(max_length=8, choices=LANG_CHOICES, default=LANG_AUTO)
    extracted_text = models.TextField(blank=True)
    output_txt = models.FileField(upload_to='ocr_outputs/%Y/%m/%d/', blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    started_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    credits_used = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_running(self):
        return self.status in (self.STATUS_PENDING, self.STATUS_PROCESSING)

    def __str__(self):
        return f'OCR #{self.pk} ({self.user})'

    @property
    def display_name(self):
        return display_name(self.input_file.name)
