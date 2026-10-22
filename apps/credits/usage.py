"""
Central LLM usage tracking.

Every provider call should be recorded with `record_usage()`. Inside a request that
charges points, wrap the work in `usage_context(user, service_key)` so each call is
linked to the user and the points charged can be attached at the end.
"""
import contextvars
from contextlib import contextmanager
from decimal import Decimal

from django.conf import settings

from .models import AIUsage

_MILLION = Decimal(1_000_000)
_current = contextvars.ContextVar('ai_usage_context', default=None)


class UsageContext:
    def __init__(self, user, service_key, units=1):
        self.user = user
        self.service_key = service_key
        self.units = max(1, int(units))      # e.g. translation chunks covered by this charge
        self.calls = 0                       # LLM calls made so far (enforced against limits.Limit.calls × units)
        self.row_ids = []

    def attach_points(self, points: int):
        """Store the points charged on the first row of this context (others stay 0)."""
        if self.row_ids:
            AIUsage.objects.filter(pk=self.row_ids[0]).update(points_charged=max(points, 0))


def current():
    return _current.get()


@contextmanager
def usage_context(user, service_key, units=1):
    ctx = UsageContext(user, service_key, units)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


def is_peak(now=None) -> bool:
    """True during DeepSeek's peak-price windows (UTC, Mon–Fri)."""
    from datetime import timezone as dt_timezone
    from django.utils import timezone
    now = (now or timezone.now()).astimezone(dt_timezone.utc)      # django.utils.timezone.utc is gone in Django 5
    if now.weekday() > 4:
        return False
    return any(a <= now.hour < b for a, b in getattr(settings, 'DEEPSEEK_PEAK_HOURS_UTC', []))


def compute_cost(model: str, prompt_tokens: int, completion_tokens: int, cache_hit_tokens: int = 0) -> Decimal:
    price = getattr(settings, 'AI_PRICING_USD_PER_M', {}).get(model)
    if not price:
        return Decimal(0)
    factor = Decimal(str(price.get('peak_multiplier', 1))) if is_peak() else Decimal(1)
    cache_hit = min(cache_hit_tokens, prompt_tokens)
    miss = prompt_tokens - cache_hit
    cost = factor * (
        Decimal(str(price['input'])) * miss
        + Decimal(str(price.get('cache_hit', price['input']))) * cache_hit
        + Decimal(str(price['output'])) * completion_tokens
    ) / _MILLION
    return cost.quantize(Decimal('0.000001'))


def compute_audio_cost(model: str, seconds: float) -> Decimal:
    per_min = getattr(settings, 'STT_PRICING_USD_PER_MIN', {}).get(model)
    if not per_min:
        return Decimal(0)
    return (Decimal(str(per_min)) * Decimal(str(seconds)) / Decimal(60)).quantize(Decimal('0.000001'))


def record_usage(model: str, usage: dict | None, success: bool = True, service_key: str = '',
                 audio_seconds: float = 0) -> AIUsage | None:
    """
    Persist one provider call. `usage` is the LLM `usage` block (may be empty on failure);
    for speech-to-text pass `audio_seconds` instead and the cost is computed per minute of audio.
    """
    usage = usage or {}
    prompt = int(usage.get('prompt_tokens', 0) or 0)
    completion = int(usage.get('completion_tokens', 0) or 0)
    cache_hit = int(usage.get('prompt_cache_hit_tokens', 0) or 0)
    ctx = _current.get()
    cost = compute_audio_cost(model, audio_seconds) if audio_seconds else compute_cost(model, prompt, completion, cache_hit)
    try:
        row = AIUsage.objects.create(
            user=ctx.user if ctx else None,
            service_key=(ctx.service_key if ctx else service_key) or '',
            model=model,
            prompt_tokens=prompt,
            cache_hit_tokens=cache_hit,
            completion_tokens=completion,
            audio_seconds=int(round(audio_seconds or 0)),
            cost_usd=cost,
            success=success,
        )
    except Exception:  # tracking must never break the user-facing call
        import logging
        logging.getLogger(__name__).exception('Failed to record AI usage')
        return None
    if ctx:
        ctx.row_ids.append(row.pk)
    return row
