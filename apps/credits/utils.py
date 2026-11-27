"""
Helper functions for the credits system.
Import these from cv_builder views to check / deduct points.
"""
from . import guards
from .models import UserCredits, ServiceCost


def get_or_create_credits(user) -> UserCredits:
    credits, _ = UserCredits.objects.get_or_create(user=user)
    return credits


def get_service_cost(service_key: str, units: int = 1) -> int:
    return ServiceCost.get_cost(service_key, units)


def check_and_deduct(user, service_key: str, units: int = 1, cost: int | None = None) -> dict:
    """
    Atomically check balance and deduct if sufficient. `cost` = an exact price already shown to the customer (a
    document service's quote, see docai_bridge); without it the price comes from the service's units.
    Returns:
        {'ok': True,  'cost': X, 'balance': Y}           – success / user exempt
        {'ok': False, 'error_code': 'insufficient_credits',
         'cost': X, 'balance': Y}                         – not enough points
    """
    from . import edition
    credits = get_or_create_credits(user)
    with edition.in_currency(credits.currency):                  # the price list of the currency of this account
        cost = get_service_cost(service_key, units) if cost is None else int(cost)

    if (reason := guards.blocked_reason(user)):
        return {'ok': False, 'error_code': reason, 'cost': cost, 'balance': credits.balance}

    if user.is_superuser:
        return {'ok': True, 'cost': 0, 'balance': credits.balance}

    if credits.is_free_now:
        return {'ok': True, 'cost': cost, 'balance': credits.balance}

    if credits.balance < cost:
        return {
            'ok': False,
            'error_code': 'insufficient_credits',
            'cost': cost,
            'balance': credits.balance,
        }

    credits.deduct(cost, service_key=service_key, description=f'AI service: {service_key}')
    return {'ok': True, 'cost': cost, 'balance': credits.balance}


def refund_service(user, service_key: str, cost: int) -> None:
    """Give back points that were deducted for a service call that failed (nothing to give back to free users)."""
    credits = get_or_create_credits(user)
    if cost <= 0 or user.is_superuser or credits.is_free_now:
        return
    credits.add(cost, description=f'Refund: {service_key} failed', action='refund')


def format_usd(points) -> str:
    """In the Gulf edition: points → riyals ("5 QAR", "5.5 QAR"), else points → dollars (below)."""
    from . import edition
    if edition.is_gulf():
        from decimal import Decimal
        value = Decimal(int(points or 0)) / 1000
        text = f'{value.quantize(Decimal("0.01"))}'.rstrip('0').rstrip('.')
        return f'{text} QAR'
    return _format_dollars(points)


def _format_dollars(points) -> str:
    """
    Points → dollars (1 point = $0.001). From $1: two decimals ("$5.80", rounded down). Below $1 the shortest exact
    form with at least one decimal: "$0.1", "$0.25", "$0.015".
    """
    from decimal import ROUND_DOWN, Decimal
    value = Decimal(int(points or 0)) / 1000
    if value >= 1:
        return f'${value.quantize(Decimal("0.01"), rounding=ROUND_DOWN)}'
    text = f'{value.quantize(Decimal("0.001")):.3f}'.rstrip('0')
    return '$' + (text + '0' if text.endswith('.') else text)


def usd_to_points(value) -> int:
    """Admin input in dollars ("1.5", "-0.25") → points (1 point = $0.001), rounded to the nearest point."""
    from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
    try:
        return int((Decimal(str(value).strip()) * 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        raise ValueError('Enter an amount in dollars, e.g. 1.5')


def credit_message(code: str, cost: int = 0, balance: int = 0) -> str:
    """User-facing text for a refused charge."""
    from django.utils.translation import gettext as _
    if code == 'rate_limited':
        return _('Too many AI requests in a short time. Please wait a while and try again.')
    if code == 'budget_exhausted':
        return _('The AI service is temporarily unavailable. Please try again later.')
    return _('Insufficient credits. This service costs %(cost)s (you have %(bal)s).') % {
        'cost': format_usd(cost), 'bal': format_usd(balance)}


def credit_error_response(cr: dict):
    """JSON response for a failed check_and_deduct (402 insufficient balance, 429 rate limit, 503 budget)."""
    from django.http import JsonResponse
    code = cr.get('error_code', 'insufficient_credits')
    status = {'rate_limited': 429, 'budget_exhausted': 503}.get(code, 402)
    return JsonResponse({'ok': False, 'error_code': code, 'error': credit_message(code, cr.get('cost', 0), cr.get('balance', 0)),
                         'cost': cr.get('cost', 0), 'balance': cr.get('balance', 0)}, status=status)


def welcome_gift_points(currency: str) -> int:
    """The welcome balance for an account in `currency`: whole riyals in the Gulf edition, else the configured dollar gift."""
    from django.conf import settings
    from .models import PointsConfig
    if currency == 'QAR':
        return int(settings.GULF_WELCOME_GIFT_QAR) * 1000
    return PointsConfig.get().new_user_gift


def grant_welcome_gift(user) -> int:
    """Give the welcome balance once (returns the points given, 0 when already given or none is configured)."""
    from .models import PointsTransaction
    credits = get_or_create_credits(user)
    if PointsTransaction.objects.filter(user=user, action=PointsTransaction.ACTION_GIFT).exists():
        return 0
    points = welcome_gift_points(credits.currency)
    if points > 0:
        credits.add(points, description='Welcome gift', action=PointsTransaction.ACTION_GIFT)
    return points
