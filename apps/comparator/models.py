from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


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
    LANG_CHOICES = [
        (LANG_AR, _('Arabic')),
        (LANG_EN, _('English')),
    ]

    user         = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comparisons')
    device_a     = models.CharField(max_length=200)
    device_b     = models.CharField(max_length=200)
    output_lang  = models.CharField(max_length=2, choices=LANG_CHOICES, default=LANG_AR)
    result_text  = models.TextField(blank=True)
    status       = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    credits_used = models.PositiveIntegerField(default=0)
    created_at   = models.DateTimeField(auto_now_add=True)
    image_a      = models.URLField(max_length=700, blank=True)
    image_b      = models.URLField(max_length=700, blank=True)
    image_a_approx = models.BooleanField(default=False)
    image_b_approx = models.BooleanField(default=False)
    images_fetched = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.device_a} vs {self.device_b} ({self.user})'
