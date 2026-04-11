from django.contrib import admin
from .models import CvAnalysis


@admin.register(CvAnalysis)
class CvAnalysisAdmin(admin.ModelAdmin):
    list_display    = ('original_filename', 'job_title', 'user', 'output_lang', 'status', 'credits_used', 'created_at')
    list_filter     = ('status', 'output_lang')
    search_fields   = ('original_filename', 'job_title', 'user__username')
    readonly_fields = ('created_at',)
