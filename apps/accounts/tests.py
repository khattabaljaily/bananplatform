from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.test import Client, TestCase, override_settings

from .models import AuditLog


User = get_user_model()


class AuditLogFilterTests(TestCase):
	def setUp(self):
		self.client = Client()
		self.admin = User.objects.create_user(username='admin01', password='StrongPass123!456', is_staff=True)
		self.user_a = User.objects.create_user(username='alpha01', password='StrongPass123!456')
		self.user_b = User.objects.create_user(username='bravo01', password='StrongPass123!456')
		self.client.force_login(self.admin)

		AuditLog.objects.create(user=self.user_a, action=AuditLog.LOGIN_SUCCESS, details='A1')
		AuditLog.objects.create(user=self.user_b, action=AuditLog.LOGIN_FAILURE, details='B1')
		AuditLog.objects.create(user=None, action=AuditLog.LOGIN_FAILURE, details='Unknown')

	def test_admin_audit_logs_can_filter_by_user(self):
		response = self.client.get(reverse('accounts:admin_audit_logs'), {'user': str(self.user_a.id)})

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].user_id, self.user_a.id)

	def test_admin_audit_logs_can_filter_unknown_user(self):
		response = self.client.get(reverse('accounts:admin_audit_logs'), {'user': 'unknown'})

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertIsNone(logs[0].user)

	def test_authenticated_request_creates_user_activity_log(self):
		self.client.force_login(self.user_a)

		response = self.client.get('/')

		self.assertEqual(response.status_code, 200)
		activity_log = AuditLog.objects.filter(user=self.user_a, action=AuditLog.USER_ACTIVITY).first()
		self.assertIsNotNone(activity_log)
		self.assertEqual(activity_log.path, '/')
		self.assertEqual(activity_log.method, 'GET')


class OperatorAccountTests(TestCase):
	"""The country given at registration picks the operator that serves the user (enjaz-operators)."""

	def _register(self, email, country):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': country, 'accept_terms': 'on'})

	def test_registration_keeps_the_country_and_its_operator(self):
		self.assertEqual(self._register('uk@example.com', 'GB').status_code, 302)
		account = User.objects.get(email='uk@example.com').operator_account
		self.assertEqual((account.country, account.operator), ('GB', 'jovia'))

	def test_a_country_whose_operator_is_not_active_yet_is_served_by_the_default(self):
		self._register('qa@example.com', 'QA')        # Banan is planned for Qatar, off for now
		self.assertEqual(User.objects.get(email='qa@example.com').operator_account.operator, 'jovia')
		self.assertContains(self.client.get('/terms/'), 'JOVIA SAT LTD')

	def test_the_country_is_required(self):
		self.assertEqual(self._register('none@example.com', '').status_code, 200)
		self.assertFalse(User.objects.filter(email='none@example.com').exists())


@override_settings(ALLOWED_HOSTS=['*'])
class OperatorDomainTests(TestCase):
	"""One deployment, one database: the domain decides the operator, its name and its developer line (enjaz-operators)."""
	BANAN, ENJAZ = 'platform.banantechnology.com', 'enjazplatform.com'

	def setUp(self):
		from enjaz_operators import registry
		self.data = registry.load()['products']['enjazplatform']['operators']['banan']
		self.was_active = self.data.get('active')
		self.data['active'] = True               # Banan's edition is planned: switch it on for these tests only
		self.addCleanup(lambda: self.data.update(active=self.was_active) if self.was_active is not None else self.data.pop('active'))

	def _register(self, host, email, country='QA'):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': country, 'accept_terms': 'on'}, HTTP_HOST=host)

	def test_each_domain_shows_its_own_name_operator_and_developer(self):
		banan = self.client.get('/terms/', HTTP_HOST=self.BANAN)
		self.assertContains(banan, 'Banan for Information Technology')
		self.assertContains(banan, 'Banan Platform')
		self.assertNotContains(banan, 'JOVIA SAT LTD')
		enjaz = self.client.get('/terms/', HTTP_HOST=self.ENJAZ)
		self.assertContains(enjaz, 'JOVIA SAT LTD')
		self.assertNotContains(enjaz, 'Banan Platform')

	def test_registering_on_a_domain_makes_the_user_that_operators_whatever_the_country(self):
		self._register(self.BANAN, 'q@example.com', country='GB')
		self.assertEqual(User.objects.get(email='q@example.com').operator_account.operator, 'banan')
		self.client.logout()
		self._register(self.ENJAZ, 'e@example.com', country='QA')
		self.assertEqual(User.objects.get(email='e@example.com').operator_account.operator, 'jovia')

	def test_a_user_of_one_operator_is_signed_out_on_the_other_domain(self):
		self._register(self.BANAN, 'q@example.com')
		self.assertEqual(self.client.get('/', HTTP_HOST=self.BANAN).status_code, 200)
		response = self.client.get('/', HTTP_HOST=self.ENJAZ)           # a banan account on the Enjaz domain
		self.assertRedirects(response, f'http://{self.BANAN}/auth/login/', fetch_redirect_response=False)
		self.assertNotIn('_auth_user_id', self.client.session)

	def test_a_host_no_operator_owns_keeps_using_the_account_operator(self):
		self._register(self.BANAN, 'q@example.com')
		self.assertEqual(self.client.get('/', HTTP_HOST='localhost').status_code, 200)
