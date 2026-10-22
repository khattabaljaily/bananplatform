from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.uploads import display_name


class PDFCleanerJob(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_COMPLETE = 'complete'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED, _('Failed')),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pdf_cleaner_jobs')
    input_file = models.FileField(upload_to='pdf_cleaner/inputs/%Y/%m/%d/')
    output_docx = models.FileField(upload_to='pdf_cleaner/outputs/%Y/%m/%d/', blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField(blank=True)
    extracted_chars = models.PositiveIntegerField(default=0)
    credits_used = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'PDF Cleaner #{self.pk} ({self.user})'

    @property
    def display_name(self):
        return display_name(self.input_file.name)
