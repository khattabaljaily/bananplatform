from django.contrib import admin
from .models import Translation


@admin.register(Translation)
class TranslationAdmin(admin.ModelAdmin):
    list_display  = ('original_filename', 'user', 'source_lang', 'target_lang', 'status', 'credits_used', 'created_at')
    list_filter   = ('status', 'source_lang', 'target_lang')
    search_fields = ('original_filename', 'user__email')
    readonly_fields = ('created_at',)
