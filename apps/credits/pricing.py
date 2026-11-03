"""
Worst-case cost and minimum price per service.

    floor = ceil_to_point( max_cost × (1+failures) × (1+payment fees) × (1+margin) )

`max_cost` comes from the hard limits in limits.py and the provider prices in settings, so the guarantee
"this price covers the worst possible charge + profit" holds for any single use, whatever the input.
One point = $0.001 (PointsConfig.points_per_dollar is fixed at 1000 by this module's assumption).
"""
import math
from decimal import Decimal

from django.conf import settings

from . import limits

POINTS_PER_DOLLAR = 1000
IMAGE_TOKENS = 1024            # DeepSeek: an image costs at most 1024 tokens
_FALLBACK_PRICE = {'input': Decimal('1.00'), 'output': Decimal('5.00')}   # unknown model: assume expensive
_MILLION = Decimal(1_000_000)


def _llm_price(model: str) -> dict:
    table = getattr(settings, 'AI_PRICING_USD_PER_M', {})
    p = table.get(model)
    if not p:
        return _FALLBACK_PRICE
    peak = Decimal(str(p.get('peak_multiplier', 1)))   # worst case = peak-hour price
    return {'input': Decimal(str(p['input'])) * peak, 'output': Decimal(str(p['output'])) * peak}


def _stt_price_per_min() -> Decimal:
    """The configured provider's price per audio minute; the most expensive known one if not configured."""
    table = getattr(settings, 'STT_PRICING_USD_PER_MIN', {})
    cfg = getattr(settings, 'STT_PROVIDERS', {}).get(getattr(settings, 'STT_PROVIDER', ''))
    if cfg and cfg['model'] in table:
        return Decimal(str(table[cfg['model']]))
    return Decimal(str(max(table.values()))) if table else Decimal('0.006')


def _model_name(limit: limits.Limit) -> str:
    return settings.DEEPSEEK_MODEL if limit.model in (limits.VISION, limits.DEEPSEEK) else limit.model


def max_cost_usd(service_key: str) -> Decimal | None:
    """Worst-case provider cost of ONE unit of the service, or None if the service has no declared limits."""
    limit = limits.for_service(service_key)
    if limit is None or limit.density_priced:      # a document service: priced by what the document is worth (docai_bridge)
        return None
    cost = Decimal(0)
    if limit.model != limits.LOCAL and (limit.in_tokens or limit.out_tokens or limit.images):
        price = _llm_price(_model_name(limit))
        per_call = (Decimal(limit.in_tokens + limit.images * IMAGE_TOKENS) * price['input']
                    + Decimal(limit.out_tokens) * price['output']) / _MILLION
        cost += per_call * limit.calls
    if limit.audio_seconds:
        cost += _stt_price_per_min() * Decimal(limit.audio_seconds) / Decimal(60)
    return cost


def multiplier() -> Decimal:
    return ((1 + Decimal(str(settings.PRICING_FAILURE_ALLOWANCE)))
            * (1 + Decimal(str(settings.PRICING_FEE_ALLOWANCE)))
            * (1 + Decimal(str(settings.PRICING_MARGIN))))


def floor_usd(service_key: str) -> Decimal | None:
    cost = max_cost_usd(service_key)
    return None if cost is None else cost * multiplier()


def floor_points(service_key: str) -> int | None:
    """Minimum price in points (rounded UP to the next point). None = no declared limits (not guaranteed)."""
    usd = floor_usd(service_key)
    if usd is None:
        return None
    return max(1, math.ceil(usd * POINTS_PER_DOLLAR))


def effective_points(service_key: str, configured: int) -> int:
    """What a user is actually charged per unit: the configured price, but never below the floor."""
    floor = floor_points(service_key)
    return configured if floor is None else max(configured, floor)
