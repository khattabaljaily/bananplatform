from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Translation(models.Model):
    LANG_EN = 'en'
    LANG_AR = 'ar'
    LANG_CHOICES = [
        (LANG_EN, _('English')),
        (LANG_AR, _('Arabic')),
    ]

    STATUS_PENDING    = 'pending'        # charged, not started
    STATUS_PROCESSING = 'processing'     # queued or running in the background worker
    STATUS_COMPLETE   = 'complete'
    STATUS_FAILED     = 'failed'
    STATUS_CHOICES  = [
        (STATUS_PENDING,    _('Pending')),
        (STATUS_PROCESSING, _('Processing')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED,   _('Failed')),
    ]

    user              = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='translations')
    original_filename = models.CharField(max_length=255)
    source_lang       = models.CharField(max_length=2, choices=LANG_CHOICES)
    target_lang       = models.CharField(max_length=2, choices=LANG_CHOICES)
    original_text     = models.TextField()
    translated_text   = models.TextField(blank=True)
    status            = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message     = models.TextField(blank=True)
    started_at        = models.DateTimeField(null=True, blank=True)
    credits_used      = models.PositiveIntegerField(default=0)
    created_at        = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = _('Translation')
        verbose_name_plural = _('Translations')

    def __str__(self):
        return f'{self.original_filename} ({self.source_lang}→{self.target_lang})'

    @property
    def is_running(self):
        return self.status in (self.STATUS_PENDING, self.STATUS_PROCESSING)

    @property
    def word_count_original(self):
        return len(self.original_text.split()) if self.original_text else 0

    @property
    def word_count_translated(self):
        return len(self.translated_text.split()) if self.translated_text else 0
