"""The edition of the platform a request is served in: the operator's currency and price list.

A balance is an integer count of THOUSANDTHS of the currency of its account (UserCredits.currency: USD for Enjaz/JOVIA,
QAR for Banan), and so is a price; people only ever see money ("$0.1", "5 QAR"), never these units. The Gulf edition (Banan, Qatar riyal) has its own price
list of WHOLE riyals, at least 1 riyal, in settings.GULF_PRICES_QAR; its cost floors are the same worst-case costs in
dollars (pricing.py) converted at the fixed rate settings.QAR_PER_USD and rounded UP to a whole riyal, so the guarantee
"price >= worst-case cost + fees + margin" holds in both. The currency is set once per request by OperatorDomainMiddleware (the operator's), and by check_and_deduct (the account's).
"""
import math
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from django.conf import settings

from . import pricing

_currency = ContextVar('credits_edition_currency', default='USD')


def set_currency(code: str):
    return _currency.set(code or 'USD')


def reset(token):
    _currency.reset(token)


@contextmanager
def in_currency(code: str):
    """Run with the price list and money format of `code` (the currency of an account's balance, or of the request's operator)."""
    token = set_currency(code)
    try:
        yield
    finally:
        reset(token)


def currency() -> str:
    return _currency.get()


def operator_currency(key: str) -> str:
    """The currency an operator sells the platform in (registry.json), 'USD' for an unknown one."""
    from enjaz_operators import registry
    try:
        return registry.get('enjazplatform', key).currency or 'USD'
    except registry.RegistryError:
        return 'USD'


def is_gulf() -> bool:
    return _currency.get() == 'QAR'


def _whole_riyal_points(points) -> int:
    """Points rounded UP to a whole riyal (1000 points), never below one riyal."""
    return max(1, math.ceil(Decimal(points) / 1000)) * 1000


def usd_points_to_qar_points(usd_points) -> int:
    """Dollar points (1 point = $0.001) -> riyal points (1 point = 0.001 QAR), rounded up to a whole riyal."""
    return _whole_riyal_points(Decimal(usd_points) * Decimal(str(settings.QAR_PER_USD)))


def gulf_price_points(service_key: str) -> int:
    """The Gulf price list entry (a unit of the service, or a dense page for a document service), in points."""
    riyals = settings.GULF_PRICES_QAR.get(service_key)
    if riyals is None:
        raise KeyError(f'No Gulf price for service {service_key!r}')
    if riyals != int(riyals) or riyals < 1:
        raise ValueError(f'Gulf price of {service_key!r} must be a whole number of riyals, at least 1')
    return int(riyals) * 1000


def gulf_floor_points(service_key: str):
    """The cost floor in riyal points (a whole riyal), or None for a document service (priced per page by enjaz-docai)."""
    floor = pricing.floor_points(service_key)
    return None if floor is None else usd_points_to_qar_points(floor)


def gulf_cost(service_key: str, units: int = 1) -> int:
    """ServiceCost.get_cost for the Gulf edition: the list price, never below the floor; same unit rules as the dollar one."""
    from . import limits
    base = gulf_price_points(service_key)
    floor = gulf_floor_points(service_key)
    if floor is None:                       # a document service: never below the page price enjaz-docai works out, in riyals
        from . import docai_bridge
        if service_key in docai_bridge.SERVICES:
            base = max(base, usd_points_to_qar_points(docai_bridge.page_price_points(service_key)))
        return base
    limit = limits.for_service(service_key)
    if limit.per_unit:
        return max(base, floor) * max(1, units)
    if limit.max_units > 1:
        return max(base, floor * max(1, units))
    return max(base, floor)
