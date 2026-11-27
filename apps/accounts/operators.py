"""Which operator serves a user of the platform (the operating model of Enjaz, package enjaz-operators): one operator
per user, chosen from the country given at registration."""
from enjaz_operators import registry

PRODUCT = 'enjazplatform'


def of_user(user):
	account = getattr(user, 'operator_account', None) if user is not None and user.is_authenticated else None
	if account is not None and account.operator:
		try:
			return registry.get(PRODUCT, account.operator)
		except registry.RegistryError:
			pass
	return registry.default(PRODUCT)


def of_request(request):
	"""ENJAZ_OPERATORS["ACCOUNT"]: the signed-in user's operator key, or None for a visitor."""
	user = getattr(request, 'user', None)
	return of_user(user).key if user is not None and user.is_authenticated else None


def of_host(request):
	"""The operator whose domain the request came to (an operator's own edition), or None on any other host."""
	return registry.for_host(PRODUCT, request.get_host()) if request is not None else None


def assign(user, country, request=None):
	"""Keep the user's country and their operator: the operator of the domain they registered on, else of their country."""
	from .models import OperatorAccount
	country = (country or '').upper()
	operator = of_host(request) or registry.for_country(PRODUCT, country)
	from apps.core.geo import visitor_country
	OperatorAccount.objects.update_or_create(user=user, defaults={'country': country, 'operator': operator.key,
	                                                                'signup_ip_country': visitor_country(request) if request is not None else ''})
	from apps.credits.utils import get_or_create_credits
	credits = get_or_create_credits(user)                        # the balance is kept in the money of the operator
	if credits.currency != operator.currency and not credits.user.points_transactions.exclude(action='gift').exists():
		credits.currency = operator.currency
		credits.save(update_fields=['currency'])
