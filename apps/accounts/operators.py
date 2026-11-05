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


def assign(user, country):
	"""Keep the user's country and the operator that serves them there."""
	from .models import OperatorAccount
	country = (country or '').upper()
	OperatorAccount.objects.update_or_create(user=user, defaults={'country': country, 'operator': registry.for_country(PRODUCT, country).key})
