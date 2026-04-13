from django.contrib import admin

from .models import CarComparison


@admin.register(CarComparison)
class CarComparisonAdmin(admin.ModelAdmin):
    list_display = ('car_a', 'car_b', 'user', 'output_lang', 'status', 'credits_used', 'created_at')
    list_filter = ('status', 'output_lang')
    search_fields = ('car_a', 'car_b', 'user__username')
    readonly_fields = ('created_at',)
