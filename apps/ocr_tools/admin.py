from django.contrib import admin

from .models import OCRJob


@admin.register(OCRJob)
class OCRJobAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'language_hint', 'status', 'credits_used', 'created_at')
    list_filter = ('status', 'language_hint')
    search_fields = ('user__username', 'input_file')
    readonly_fields = ('created_at',)
