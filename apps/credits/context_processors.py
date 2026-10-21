"""
Credits context processor — injects user balance and service costs into all templates.
"""
import json


def credits_context(request):
    if not request.user.is_authenticated:
        return {}
    try:
        from .utils import get_or_create_credits
        from .models import ServiceCost
        creds = get_or_create_credits(request.user)
        ServiceCost.ensure_defaults()
        costs = {sc.service_key: sc.effective_cost for sc in ServiceCost.objects.all()}
        return {
            'user_credits': creds,
            'ai_service_costs_json': json.dumps(costs),
        }
    except Exception:
        return {}
