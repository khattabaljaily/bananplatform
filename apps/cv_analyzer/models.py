from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core import languages


class CvAnalysis(models.Model):
    LANG_EN = 'en'
    LANG_AR = 'ar'
    LANG_CHOICES = languages.CHOICES        # every site language

    STATUS_PENDING  = 'pending'
    STATUS_PROCESSING = 'processing'     # queued or running in the background worker
    STATUS_COMPLETE = 'complete'
    STATUS_FAILED   = 'failed'
    STATUS_CHOICES  = [
        (STATUS_PENDING,  _('Pending')),
        (STATUS_PROCESSING, _('Processing')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED,   _('Failed')),
    ]

    user             = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cv_analyses')
    original_filename = models.CharField(max_length=255)
    original_text    = models.TextField()
    job_title        = models.CharField(max_length=200, blank=True)
    result_text      = models.TextField(blank=True)
    output_lang      = models.CharField(max_length=languages.MAX_LENGTH, choices=LANG_CHOICES, default=LANG_AR)
    status           = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    credits_used     = models.PositiveIntegerField(default=0)
    created_at       = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_running(self):
        return self.status in (self.STATUS_PENDING, self.STATUS_PROCESSING)

    def __str__(self):
        return f'{self.original_filename} ({self.user})'
