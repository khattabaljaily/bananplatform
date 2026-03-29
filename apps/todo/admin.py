from django.contrib import admin

from .models import SmartTask


@admin.register(SmartTask)
class SmartTaskAdmin(admin.ModelAdmin):
    list_display = ('title', 'status', 'importance', 'urgency', 'energy', 'due_date', 'updated_at')
    list_filter = ('status', 'energy', 'is_recurring', 'due_date')
    search_fields = ('title', 'description', 'recurrence_rule')
    readonly_fields = ('created_at', 'updated_at', 'completed_at')
