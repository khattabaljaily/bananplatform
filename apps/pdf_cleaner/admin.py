from django.contrib import admin

from .models import PDFCleanerJob


@admin.register(PDFCleanerJob)
class PDFCleanerJobAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'status', 'extracted_chars', 'credits_used', 'created_at')
    list_filter = ('status',)
    search_fields = ('user__username', 'input_file')
    readonly_fields = ('created_at',)
