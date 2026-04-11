from django.contrib import admin
from .models import Summary


@admin.register(Summary)
class SummaryAdmin(admin.ModelAdmin):
    list_display  = ('original_filename', 'user', 'length', 'output_lang', 'status', 'credits_used', 'created_at')
    list_filter   = ('status', 'length', 'output_lang')
    search_fields = ('original_filename', 'user__username')
    readonly_fields = ('created_at',)
