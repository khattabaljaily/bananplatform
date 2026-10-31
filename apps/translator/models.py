from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core import languages


class Translation(models.Model):
    LANG_EN = 'en'
    LANG_AR = 'ar'
    LANG_CHOICES = languages.CHOICES        # every site language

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

    QUALITY_STANDARD  = 'standard'       # text only, DeepSeek
    QUALITY_FORMATTED = 'formatted'      # Claude Haiku, organised paragraphs, PDF
    QUALITY_PREMIUM   = 'premium'        # Claude Sonnet, the original design rebuilt page by page
    QUALITY_CHOICES = [
        (QUALITY_STANDARD,  _('Standard')),
        (QUALITY_FORMATTED, _('Formatted PDF')),
        (QUALITY_PREMIUM,   _('Premium')),
    ]

    user              = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='translations')
    original_filename = models.CharField(max_length=255)
    source_lang       = models.CharField(max_length=languages.MAX_LENGTH, choices=LANG_CHOICES)
    target_lang       = models.CharField(max_length=languages.MAX_LENGTH, choices=LANG_CHOICES)
    quality           = models.CharField(max_length=10, choices=QUALITY_CHOICES, default=QUALITY_STANDARD)
    page_count        = models.PositiveSmallIntegerField(default=0)          # premium: pages rebuilt
    source_file       = models.FileField(upload_to='translator_inputs/%Y/%m/', blank=True)   # premium: the uploaded PDF
    output_pdf        = models.FileField(upload_to='translator_outputs/%Y/%m/', blank=True)  # premium: the rebuilt PDF
    design            = models.TextField(blank=True)    # premium: JSON of each page's HTML/CSS, the source of the Word copy
    original_text     = models.TextField(blank=True)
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
    def service_key(self):
        """The priced service this job was charged under."""
        return {self.QUALITY_FORMATTED: 'translate_pdf', self.QUALITY_PREMIUM: 'translate_premium'}.get(self.quality, 'translate')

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
    def word_count_original(self):
        return len(self.original_text.split()) if self.original_text else 0

    @property
    def word_count_translated(self):
        return len(self.translated_text.split()) if self.translated_text else 0
