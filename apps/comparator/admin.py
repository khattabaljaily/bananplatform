from django.contrib import admin
from .models import Comparison


@admin.register(Comparison)
class ComparisonAdmin(admin.ModelAdmin):
    list_display  = ('device_a', 'device_b', 'user', 'output_lang', 'status', 'credits_used', 'created_at')
    list_filter   = ('status', 'output_lang')
    search_fields = ('device_a', 'device_b', 'user__username')
    readonly_fields = ('created_at',)
