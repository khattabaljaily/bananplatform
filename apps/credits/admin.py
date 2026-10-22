from django.contrib import admin
from .models import TopUp, AIUsage, PointsConfig, UserCredits, PointsTransaction, ServiceCost


@admin.register(PointsConfig)
class PointsConfigAdmin(admin.ModelAdmin):
    list_display = ('points_per_dollar', 'new_user_gift')


@admin.register(UserCredits)
class UserCreditsAdmin(admin.ModelAdmin):
    list_display  = ('user', 'balance', 'is_exempt', 'free_until')
    list_filter   = ('is_exempt',)
    search_fields = ('user__username', 'user__email')
    raw_id_fields = ('user',)


@admin.register(PointsTransaction)
class PointsTransactionAdmin(admin.ModelAdmin):
    list_display  = ('user', 'delta', 'action', 'service_key', 'created_at')
    list_filter   = ('action',)
    search_fields = ('user__username', 'description')
    readonly_fields = ('created_at',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ServiceCost)
class ServiceCostAdmin(admin.ModelAdmin):
    list_display = ('service_key', 'service_name', 'base_cost', 'floor_cost', 'effective_cost', 'status')
    readonly_fields = ('floor_cost', 'effective_cost')

    @admin.display(description='Status')
    def status(self, obj):
        if obj.floor_cost is None:
            return 'NO LIMITS DECLARED'
        return 'OK' if obj.base_cost >= obj.floor_cost else f'BELOW FLOOR (charged {obj.effective_cost})'


@admin.register(AIUsage)
class AIUsageAdmin(admin.ModelAdmin):
    list_display  = ('created_at', 'service_key', 'user', 'model', 'prompt_tokens', 'completion_tokens', 'cost_usd', 'points_charged', 'success')
    list_filter   = ('service_key', 'model', 'success')
    search_fields = ('user__username', 'user__email')
    date_hierarchy = 'created_at'
    raw_id_fields = ('user',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(TopUp)
class TopUpAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'provider', 'amount_cents', 'currency', 'points', 'status', 'refunded_cents', 'paid_at')
    list_filter = ('provider', 'status', 'currency')
    search_fields = ('user__username', 'user__email', 'stripe_session_id', 'payment_intent', 'paypal_order_id', 'paypal_capture_id')
    readonly_fields = [f.name for f in TopUp._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
