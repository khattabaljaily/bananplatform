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
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def setUp(self):
		from enjaz_operators import registry
		self.data = registry.load()['products']['enjazplatform']['operators']['banan']
		self.was_active = self.data.get('active')
		self.data['active'] = True               # Banan's edition is planned: switch it on for these tests only
		self.addCleanup(lambda: self.data.update(active=self.was_active) if self.was_active is not None else self.data.pop('active'))

	def _register(self, host, email, country='QA'):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': country, 'accept_terms': 'on', 'confirm_residency': 'on'}, HTTP_HOST=host)

	def test_each_domain_shows_its_own_name_operator_and_developer(self):
		banan = self.client.get('/terms/', HTTP_HOST=self.BANAN)
		self.assertContains(banan, 'Banan for Information Technology')
		self.assertContains(banan, 'Banan Platform')
		self.assertNotContains(banan, 'JOVIA SAT LTD')
		enjaz = self.client.get('/terms/', HTTP_HOST=self.ENJAZ)
		self.assertContains(enjaz, 'JOVIA SAT LTD')
		self.assertNotContains(enjaz, 'Banan Platform')

	def test_registering_on_a_domain_makes_the_user_that_operators_whatever_the_country_it_takes(self):
		self._register(self.BANAN, 'q@example.com', country='QA')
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


@override_settings(ALLOWED_HOSTS=['*'])
class OperatorBrandTests(TestCase):
	"""Banan's edition shows nothing of Enjaz's look: logos, icons, colours, name, sign-in texts, PWA manifest."""
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def test_banan_pages_carry_the_banan_brand_and_no_enjaz_logo(self):
		for url in ('/auth/login/', '/auth/register/', '/auth/password-reset/', '/about/', '/terms/'):
			page = self.client.get(url, HTTP_HOST=self.BANAN).content.decode()
			self.assertIn('img/brand/banan/', page, url)
			for enjaz in ('img/logo/logo-', 'img/pwa/', 'Achieve More', 'Enjaz Platform'):
				self.assertNotIn(enjaz, page, f'{url}: {enjaz}')

	def test_the_enjaz_domain_keeps_its_own_logos(self):
		page = self.client.get('/auth/login/', HTTP_HOST=self.ENJAZ).content.decode()
		self.assertIn('img/logo/logo-', page)
		self.assertNotIn('img/brand/banan', page)

	def test_the_pwa_manifest_and_the_pdf_footer_follow_the_brand(self):
		import json
		banan = json.loads(self.client.get('/manifest.webmanifest', HTTP_HOST=self.BANAN).content)
		self.assertEqual(banan['name'], 'Banan Platform')
		self.assertTrue(all('brand/banan' in i['src'] for i in banan['icons']))
		enjaz = json.loads(self.client.get('/manifest.webmanifest', HTTP_HOST=self.ENJAZ).content)
		self.assertEqual(enjaz['name'], 'Enjaz Platform')
		from apps.core import branding
		self.assertEqual(branding.for_operator('banan').pdf_footer, 'Created on bananplatform.com')
		self.assertEqual(branding.for_operator('jovia').pdf_footer, 'Created on enjazplatform.com')


@override_settings(ALLOWED_HOSTS=['*'])
class GulfSignupTests(TestCase):
	"""Banan's edition (domain) takes only the Gulf countries; JOVIA's takes any."""
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def _register(self, host, email, country):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': country, 'accept_terms': 'on', 'confirm_residency': 'on'}, HTTP_HOST=host)

	def test_the_country_list_on_banans_domain_is_qatar_only_for_now(self):
		page = self.client.get(reverse('accounts:register'), HTTP_HOST=self.BANAN)
		options = [o for o in page.context['form'].fields['country'].choices]
		self.assertEqual([c for c, _ in options], ['QA'])
		self.assertEqual(page.context['form'].fields['country'].initial, 'QA')

	def test_another_country_is_refused_on_banans_domain_but_fine_on_enjazs(self):
		for other in ('GB', 'SA', 'AE'):
			self.assertEqual(self._register(self.BANAN, f'{other}@example.com', other).status_code, 200)
			self.assertFalse(User.objects.filter(email=f'{other}@example.com').exists())
		self.assertEqual(self._register(self.BANAN, 'qa@example.com', 'QA').status_code, 302)
		self.assertEqual(User.objects.get(email='qa@example.com').operator_account.operator, 'banan')
		self.client.logout()
		self.assertEqual(self._register(self.ENJAZ, 'gb2@example.com', 'GB').status_code, 302)


class BananInterfaceLanguagesTests(TestCase):
	"""Banan's edition shows its screens in Arabic and English only, but services can still write documents in every language."""

	@override_settings(LANGUAGES=[('en', 'English'), ('ar', 'العربية')])
	def test_the_menu_offers_two_languages_and_the_output_picker_all_of_them(self):
		menu = self.client.get('/about/').content.decode()
		self.assertIn('English', menu)
		for other in ('Türkçe', 'Français', 'Deutsch', '日本語'):
			self.assertNotIn(other, menu)
		from apps.core import languages
		self.assertIn('tr', languages.CODES)                          # a document can still be written in Turkish
		self.assertEqual(languages.supported('tr'), 'tr')



@override_settings(ALLOWED_HOSTS=['*'])
class QatarOnlyTests(TestCase):
	"""Banan's edition: a written declaration of residence, the connection country kept, and the site closed outside Qatar."""
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def _register(self, host, email, **extra):
		pw = 'StrongPass123!456'
		data = {'email': email, 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on', **extra}
		return self.client.post(reverse('accounts:register'), data, HTTP_HOST=host, **{k: v for k, v in extra.items() if k.startswith('HTTP_')})

	def test_banan_registration_needs_the_residence_declaration_and_keeps_the_connection_country(self):
		self.assertEqual(self._register(self.BANAN, 'a@example.com').status_code, 200)             # no declaration: refused
		self.assertFalse(User.objects.filter(email='a@example.com').exists())
		pw = 'StrongPass123!456'
		response = self.client.post(reverse('accounts:register'), {
			'email': 'b@example.com', 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on',
			'confirm_residency': 'on'}, HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='SA')
		self.assertEqual(response.status_code, 302)
		self.assertEqual(User.objects.get(email='b@example.com').operator_account.signup_ip_country, 'SA')   # recorded, not blocked

	def test_enjaz_registration_has_no_residence_declaration(self):
		page = self.client.get(reverse('accounts:register'), HTTP_HOST=self.ENJAZ)
		self.assertNotIn('confirm_residency', page.context['form'].fields)

	@override_settings(ALLOWED_COUNTRIES=['QA'])
	def test_the_instance_is_closed_to_visitors_connecting_from_outside_qatar(self):
		blocked = self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='SA')
		self.assertEqual(blocked.status_code, 403)
		self.assertContains(blocked, 'Qatar', status_code=403)
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='QA').status_code, 200)
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN).status_code, 200)             # no country known: passes
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='XX').status_code, 200)
		self.assertNotEqual(self.client.post('/credits/stripe/webhook/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='IE').status_code, 403)
		self.assertNotEqual(self.client.get('/static/css/app.css', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='SA').status_code, 403)

	def test_without_a_limit_any_country_gets_in(self):
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.ENJAZ, HTTP_CF_IPCOUNTRY='SA').status_code, 200)
