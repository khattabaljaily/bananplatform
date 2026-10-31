from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core import languages


class Comparison(models.Model):
    STATUS_PENDING  = 'pending'
    STATUS_COMPLETE = 'complete'
    STATUS_FAILED   = 'failed'
    STATUS_CHOICES  = [
        (STATUS_PENDING,  _('Pending')),
        (STATUS_COMPLETE, _('Complete')),
        (STATUS_FAILED,   _('Failed')),
    ]

    LANG_AR = 'ar'
    LANG_EN = 'en'
    LANG_CHOICES = languages.CHOICES        # every site language

    user         = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comparisons')
    device_a     = models.CharField(max_length=200)
    device_b     = models.CharField(max_length=200)
    output_lang  = models.CharField(max_length=languages.MAX_LENGTH, choices=LANG_CHOICES, default=LANG_AR)
    result_text  = models.TextField(blank=True)
    status       = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    credits_used = models.PositiveIntegerField(default=0)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.device_a} vs {self.device_b} ({self.user})'
