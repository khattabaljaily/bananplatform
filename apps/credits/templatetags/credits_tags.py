from django import template
from django.utils.html import format_html

from ..utils import format_usd, get_service_cost

register = template.Library()


def _ltr(text: str):
    # keep "$0.015" in one piece inside right-to-left pages
    return format_html('<bdi dir="ltr">{}</bdi>', text)


@register.filter
def usd(points):
    """{{ user_credits.balance|usd }} → $0.050"""
    return _ltr(format_usd(points))


@register.simple_tag
def price(service_key, units=1):
    """{% price 'summarize' %} → the price users are actually charged for the service (never below its floor)."""
    return _ltr(format_usd(get_service_cost(service_key, units)))


@register.filter
def usd_signed(points):
    """Transaction amounts: +$1.000 / −$0.015"""
    points = int(points or 0)
    sign = '+' if points >= 0 else '−'
    return _ltr(f'{sign}{format_usd(abs(points))}')


@register.filter
def usd_plain(points):
    """Points → plain decimal dollars for form inputs: 200 → 0.2, 1500 → 1.5, 15 → 0.015"""
    from decimal import Decimal
    text = f'{Decimal(int(points or 0)) / 1000:.3f}'.rstrip('0')
    return text + '0' if text.endswith('.') else text
