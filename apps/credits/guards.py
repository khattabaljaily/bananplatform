"""
Spend guards: the last line of defence against AI consumption that is not paid for.

Prices already cover the worst case of every single use (pricing.py). These guards bound what a *series* of uses,
a bug or an attacker can cost: a global monthly budget, a per-user hourly call limit, and a per-user daily refund
limit (a refunded request still cost us the provider bill, so endless "failing" requests would be a leak).
"""
import time
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import AIUsage, PointsTransaction

_CACHE_SECONDS = 60
_spend_cache = {'at': 0.0, 'month': None, 'value': Decimal(0)}


def spend_this_month_usd(force: bool = False) -> Decimal:
    """Provider cost recorded since the 1st of this month (cached for a minute: this runs before every AI call)."""
    now = timezone.now()
    month = (now.year, now.month)
    if force or _spend_cache['month'] != month or time.time() - _spend_cache['at'] > _CACHE_SECONDS:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        total = AIUsage.objects.filter(created_at__gte=start).aggregate(s=Sum('cost_usd'))['s'] or Decimal(0)
        _spend_cache.update(at=time.time(), month=month, value=Decimal(total))
    return _spend_cache['value']


def reset_cache():
    _spend_cache.update(at=0.0, month=None, value=Decimal(0))


def blocked_reason(user) -> str | None:
    """'budget_exhausted' | 'rate_limited' | None. Superusers (admins testing) are exempt."""
    if user.is_superuser:
        return None
    if spend_this_month_usd() >= Decimal(str(settings.AI_MONTHLY_BUDGET_USD)):
        return 'budget_exhausted'
    now = timezone.now()
    if AIUsage.objects.filter(user=user, created_at__gte=now - timedelta(hours=1)).count() >= settings.AI_MAX_CALLS_PER_HOUR:
        return 'rate_limited'
    if PointsTransaction.objects.filter(user=user, action=PointsTransaction.ACTION_REFUND,
                                        created_at__gte=now - timedelta(days=1)).count() >= settings.AI_MAX_REFUNDS_PER_DAY:
        return 'rate_limited'
    return None
