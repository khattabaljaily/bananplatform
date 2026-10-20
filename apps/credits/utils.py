"""
Helper functions for the credits system.
Import these from cv_builder views to check / deduct points.
"""
from .models import UserCredits, ServiceCost


def get_or_create_credits(user) -> UserCredits:
    credits, _ = UserCredits.objects.get_or_create(user=user)
    return credits


def get_service_cost(service_key: str) -> int:
    return ServiceCost.get_cost(service_key)


def check_and_deduct(user, service_key: str) -> dict:
    """
    Atomically check balance and deduct if sufficient.
    Returns:
        {'ok': True,  'cost': X, 'balance': Y}           – success / user exempt
        {'ok': False, 'error_code': 'insufficient_credits',
         'cost': X, 'balance': Y}                         – not enough points
    """
    cost    = get_service_cost(service_key)
    credits = get_or_create_credits(user)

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
    """Give back points that were deducted for a service call that failed."""
    credits = get_or_create_credits(user)
    credits.add(cost, description=f'Refund: {service_key} failed', action='refund')
