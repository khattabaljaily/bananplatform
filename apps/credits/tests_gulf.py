"""The Gulf edition (Banan, Qatar riyal): whole-riyal prices of its own list, never below the cost floors; Stripe never credits it."""
import math

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from enjaz_operators import registry

from apps.accounts import operators
from . import edition, pricing
from .models import SERVICE_COST_DEFAULTS, ServiceCost, TopUp
from .utils import check_and_deduct, format_usd, get_or_create_credits

User = get_user_model()


class GulfPriceListTests(TestCase):
	def test_every_service_has_a_whole_riyal_price_of_at_least_one(self):
		self.assertEqual(set(settings.GULF_PRICES_QAR), set(SERVICE_COST_DEFAULTS))
		for key, riyals in settings.GULF_PRICES_QAR.items():
			self.assertIsInstance(riyals, int, key)
			self.assertGreaterEqual(riyals, 1, key)
			self.assertEqual(edition.gulf_price_points(key) % 1000, 0, key)

	def test_every_price_covers_its_cost_floor_converted_to_riyals(self):
		for key in SERVICE_COST_DEFAULTS:
			floor = edition.gulf_floor_points(key)
			if floor is not None:
				self.assertGreaterEqual(edition.gulf_cost(key), floor, key)
				self.assertEqual(floor % 1000, 0, key)

	def test_a_gulf_price_is_never_below_the_enjaz_price_in_dollars(self):
		"""The riyal list earns more than the dollar one: its price in dollars is at least the Enjaz price."""
		ServiceCost.ensure_defaults()
		for key in SERVICE_COST_DEFAULTS:
			enjaz_usd = ServiceCost.get_cost(key)
			with edition.in_currency("QAR"):
				gulf_usd = ServiceCost.get_cost(key) / settings.QAR_PER_USD
			self.assertGreaterEqual(gulf_usd, enjaz_usd * 0.999, key)

	def test_the_edition_picks_the_list_and_the_label(self):
		ServiceCost.ensure_defaults()
		self.assertEqual(ServiceCost.get_cost('summary'), 100)                    # Enjaz: $0.1
		with edition.in_currency("QAR"):
			self.assertEqual(ServiceCost.get_cost('summary'), 1000)               # Gulf: 1 riyal
			self.assertEqual(format_usd(5000), '5 QAR')
			self.assertEqual(format_usd(5500), '5.5 QAR')
		self.assertEqual(format_usd(100), '$0.1')
		with edition.in_currency("USD"):
			self.assertEqual(format_usd(100), '$0.1')

	def test_the_price_shown_is_the_price_charged_to_a_gulf_user(self):
		user = User.objects.create_user('q@example.com', 'q@example.com', 'x')
		from .models import UserCredits
		from apps.accounts.models import OperatorAccount
		operators.assign(user, 'QA')
		OperatorAccount.objects.filter(user=user).update(operator='banan')
		UserCredits.objects.filter(user=user).update(currency='QAR')
		before = get_or_create_credits(user).balance
		get_or_create_credits(user).add(20000)
		result = check_and_deduct(user, 'cover_letter')
		self.assertTrue(result['ok'])
		self.assertEqual(result['cost'], 4000)
		self.assertEqual(UserCredits.objects.get(user=user).balance, before + 16000)


@override_settings(ALLOWED_HOSTS=['*'])
class GulfPaymentTests(TestCase):
	BANAN = 'bananplatform.com'

	def setUp(self):
		self.op = registry.load()['products']['enjazplatform']['operators']['banan']
		self.was = self.op.get('active')
		self.op['active'] = True
		self.addCleanup(lambda: self.op.update(active=self.was) if self.was is not None else self.op.pop('active'))
		pw = 'StrongPass123!456'
		self.client.post(reverse('accounts:register'), {'email': 'g@example.com', 'password': pw, 'password_confirm': pw,
		                                                 'country': 'QA', 'accept_terms': 'on', 'confirm_residency': 'on'}, HTTP_HOST=self.BANAN)
		self.user = User.objects.get(email='g@example.com')

	def test_a_banan_account_is_kept_in_riyals_and_an_enjaz_one_in_dollars(self):
		self.assertEqual(get_or_create_credits(self.user).currency, 'QAR')
		pw = 'StrongPass123!456'
		self.client.logout()
		self.client.post(reverse('accounts:register'), {'email': 'u@example.com', 'password': pw, 'password_confirm': pw,
		                                                 'country': 'GB', 'accept_terms': 'on'}, HTTP_HOST='enjazplatform.com')
		self.assertEqual(get_or_create_credits(User.objects.get(email='u@example.com')).currency, 'USD')

	def test_the_add_funds_page_offers_riyal_packs_and_no_card_payment(self):
		page = self.client.get(reverse('credits:add_funds'), HTTP_HOST=self.BANAN)
		self.assertContains(page, '20 QAR')
		self.assertContains(page, '200 QAR')
		self.assertNotContains(page, 'US dollars')
		self.assertNotContains(page, 'Stripe')

	@override_settings(STRIPE_SECRET_KEY='sk_test', STRIPE_WEBHOOK_SECRET='whsec_x')
	def test_a_gulf_user_can_never_start_a_dollar_checkout(self):
		from . import payments
		with self.assertRaises(ValueError):
			payments.create_checkout(self.user, 10, 'http://x/s', 'http://x/c')
		self.assertFalse(TopUp.objects.filter(user=self.user).exists())

	@override_settings(STRIPE_WEBHOOK_SECRET='whsec_x')
	def test_a_stripe_payment_link_session_is_not_credited_to_a_gulf_user(self):
		from . import payments
		session = {'id': 'cs_test_1', 'payment_link': 'plink_1', 'payment_status': 'paid', 'client_reference_id': str(self.user.pk),
		           'amount_total': 1000, 'currency': 'usd'}
		self.assertIsNone(payments.fulfill_session(session))
		self.assertFalse(TopUp.objects.filter(stripe_session_id='cs_test_1').exists())


@override_settings(ALLOWED_HOSTS=['*'])
class GulfPagesAndMailTests(TestCase):
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def setUp(self):
		self.op = registry.load()['products']['enjazplatform']['operators']['banan']
		self.was = self.op.get('active')
		self.op['active'] = True
		self.addCleanup(lambda: self.op.update(active=self.was) if self.was is not None else self.op.pop('active'))

	def test_the_legal_pages_of_banans_edition_are_qatari_and_in_riyals(self):
		for page, words in (('core:terms', ['247136', 'القانون', 'ريال']), ('core:privacy', ['13) لسنة 2016', 'ألمانيا']),
		                    ('core:refund_policy', ['7 أيام', 'القطري'])):
			for lang in ('ar', 'en'):
				response = self.client.get(reverse(page), HTTP_HOST=self.BANAN, HTTP_ACCEPT_LANGUAGE=lang)
				self.assertEqual(response.status_code, 200)
				self.assertContains(response, 'Banan for Information Technology')
				for forbidden in ('JOVIA', 'Stripe', 'England', 'UK GDPR', 'Enjaz Information Technology'):
					self.assertNotContains(response, forbidden)
		self.client.cookies['django_language'] = 'ar'
		terms = self.client.get(reverse('core:terms'), HTTP_HOST=self.BANAN).content.decode()
		self.assertIn('رصيد مدفوع مسبقاً بالريال القطري', terms)
		self.assertIn('الدوحة', terms)

	def test_the_enjaz_domain_keeps_its_own_legal_pages(self):
		self.client.cookies['django_language'] = 'ar'
		terms = self.client.get(reverse('core:terms'), HTTP_HOST=self.ENJAZ).content.decode()
		self.assertIn('JOVIA SAT LTD', terms)
		self.assertNotIn('رصيد مدفوع مسبقاً بالريال القطري', terms)

	def test_the_contact_page_of_each_edition(self):
		banan = self.client.get(reverse('core:contact'), HTTP_HOST=self.BANAN).content.decode()
		self.assertIn('support@banantechnology.com', banan)
		self.assertIn('97433933700', banan)
		self.assertNotIn('joviasat', banan)
		enjaz = self.client.get(reverse('core:contact'), HTTP_HOST=self.ENJAZ).content.decode()
		self.assertIn('enjazplatform@joviasat.co.uk', enjaz)

	def test_mail_leaves_from_the_mailbox_of_the_requests_operator(self):
		from unittest import mock
		from PROJECT import mailer
		boxes = {'banan': {'from_name': 'Banan Platform', 'noreply': {'HOST': 'mail.b.test', 'PORT': 465, 'USER': 'noreply@b.test', 'PASSWORD': 'p'}}}
		with mock.patch.object(mailer, '_all', return_value=boxes):
			token = mailer.set_operator('banan')
			try:
				backend = mailer.OperatorEmailBackend()
			finally:
				mailer.reset(token)
			self.assertEqual((backend.host, backend.username, backend.sender), ('mail.b.test', 'noreply@b.test', 'Banan Platform <noreply@b.test>'))
			other = mailer.OperatorEmailBackend()                       # no operator: the default settings
			self.assertEqual(other.sender, '')
			self.assertEqual(mailer.mailbox('banan', 'support'), {})


class SendMailUsesTheOperatorMailboxTests(TestCase):
	"""django.core.mail.send_mail passes username=None and password=None: the operator's mailbox must still be used."""

	def test_send_mail_style_none_arguments_do_not_hide_the_operators_mailbox(self):
		from unittest import mock
		from PROJECT import mailer
		boxes = {'banan': {'from_name': 'Banan Platform', 'noreply': {'HOST': 'mail.b.test', 'PORT': 465, 'USER': 'noreply@b.test', 'PASSWORD': 'p'}}}
		with mock.patch.object(mailer, '_all', return_value=boxes):
			token = mailer.set_operator('banan')
			try:
				backend = mailer.OperatorEmailBackend(username=None, password=None, fail_silently=False)
			finally:
				mailer.reset(token)
		self.assertEqual((backend.host, backend.username, backend.password), ('mail.b.test', 'noreply@b.test', 'p'))
