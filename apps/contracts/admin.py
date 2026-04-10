from django.contrib import admin
from .models import Contract


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display  = ('title', 'contract_type', 'user', 'status', 'language', 'is_public', 'created_at')
    list_filter   = ('contract_type', 'status', 'language', 'is_public')
    search_fields = ('title', 'party_a_name', 'party_b_name', 'user__username')
    readonly_fields = ('slug', 'created_at', 'updated_at')
