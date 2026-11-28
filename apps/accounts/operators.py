"""The operator of this platform: Banan for Information Technology W.L.L. (the enjaz-operators register keeps its legal data).
Every user, host and request is served by it; the functions stay so the rest of the code asks one place."""
from enjaz_operators import registry

PRODUCT = 'enjazplatform'
KEY = 'banan'


def current():
	return registry.get(PRODUCT, KEY)


def of_user(user=None):
	return current()


def of_request(request=None):
	"""ENJAZ_OPERATORS["ACCOUNT"]: the operator key."""
	return KEY


def of_host(request=None):
	return current()


def assign(user, country, request=None):
	"""Keep the user's country, the operator and where the sign-up connection came from; the balance is in the operator's money."""
	from .models import OperatorAccount
	country = (country or '').upper()
	operator = current()
	from apps.core.geo import visitor_country
	OperatorAccount.objects.update_or_create(user=user, defaults={'country': country, 'operator': operator.key,
	                                                                'signup_ip_country': visitor_country(request) if request is not None else ''})
	from apps.credits.utils import get_or_create_credits
	credits = get_or_create_credits(user)
	if credits.currency != operator.currency and not credits.user.points_transactions.exclude(action='gift').exists():
		credits.currency = operator.currency
		credits.save(update_fields=['currency'])
