from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core import languages


class Summary(models.Model):
    LENGTH_SHORT    = 'short'
    LENGTH_MEDIUM   = 'medium'
    LENGTH_DETAILED = 'detailed'
    LENGTH_CHOICES  = [
        (LENGTH_SHORT,    _('Short')),
        (LENGTH_MEDIUM,   _('Medium')),
        (LENGTH_DETAILED, _('Detailed')),
    ]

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

    QUALITY_STANDARD  = 'standard'       # DeepSeek, text
    QUALITY_FORMATTED = 'formatted'      # Claude Haiku, clean PDF
    QUALITY_PREMIUM   = 'premium'        # Claude Opus (high effort), designed PDF + Word in the same design
    QUALITY_CHOICES = [
        (QUALITY_STANDARD,  _('Standard')),
        (QUALITY_FORMATTED, _('Formatted PDF')),
        (QUALITY_PREMIUM,   _('Premium')),
    ]

    user              = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='summaries')
    original_filename = models.CharField(max_length=255)
    original_text     = models.TextField()
    summary_text      = models.TextField(blank=True)
    quality           = models.CharField(max_length=10, choices=QUALITY_CHOICES, default=QUALITY_STANDARD)
    source_file       = models.FileField(upload_to='summarizer_inputs/%Y/%m/', blank=True)    # a PDF: the file itself is what the model reads
    output_pdf        = models.FileField(upload_to='summarizer_outputs/%Y/%m/', blank=True)   # formatted / premium: the PDF shown and downloaded
    design            = models.TextField(blank=True)       # premium: JSON of the designed page (HTML + CSS), the source of the Word copy
    length            = models.CharField(max_length=10, choices=LENGTH_CHOICES, default=LENGTH_MEDIUM)
    output_lang       = models.CharField(max_length=languages.MAX_LENGTH, choices=LANG_CHOICES, default=LANG_AR)
    status            = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    credits_used      = models.PositiveIntegerField(default=0)
    created_at        = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def service_key(self):
        """The priced service this job was charged under."""
        return {self.QUALITY_FORMATTED: 'summarize_pdf', self.QUALITY_PREMIUM: 'summarize_premium'}.get(self.quality, 'summarize')

    @property
    def has_pdf(self):
        return bool(self.output_pdf)

    @property
    def is_running(self):
        return self.status in (self.STATUS_PENDING, self.STATUS_PROCESSING)

    def __str__(self):
        return f'{self.original_filename} ({self.user})'

    @property
    def word_count_in(self):
        return len(self.original_text.split())

    @property
    def word_count_out(self):
        return len(self.summary_text.split()) if self.summary_text else 0
