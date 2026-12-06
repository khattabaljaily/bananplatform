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



	def test_the_country_is_required(self):
		self.assertEqual(self._register('none@example.com', '').status_code, 200)
		self.assertFalse(User.objects.filter(email='none@example.com').exists())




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




@override_settings(ALLOWED_HOSTS=['*'])
class GulfSignupTests(TestCase):
	"""Banan's edition (domain) offers a plain country list, aimed at no particular audience."""
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def _register(self, host, email, country):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': country, 'accept_terms': 'on'}, HTTP_HOST=host)

	def test_the_country_list_has_every_country_with_none_preselected(self):
		page = self.client.get(reverse('accounts:register'), HTTP_HOST=self.BANAN)
		codes = [c for c, _ in page.context['form'].fields['country'].choices if c]
		self.assertTrue({'QA', 'EG', 'GB', 'US', 'JP'} <= set(codes))
		self.assertIsNone(page.context['form'].fields['country'].initial)

	def test_a_country_anywhere_registers(self):
		for email, country in (('eg@example.com', 'EG'), ('gb@example.com', 'GB')):
			self.assertEqual(self._register(self.BANAN, email, country).status_code, 302)
			self.client.logout()

	def test_the_terms_ask_no_residence_declaration(self):
		for lang in ('ar', 'en'):
			self.client.cookies['django_language'] = lang
			page = self.client.get(reverse('core:terms'), HTTP_HOST=self.BANAN)
			self.assertNotContains(page, 'الدول العربية')
			self.assertNotContains(page, 'Arab countr')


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
	"""Banan's edition: no residence declaration, the connection country kept, and the site closed outside Qatar."""
	BANAN, ENJAZ = 'bananplatform.com', 'enjazplatform.com'

	def _register(self, host, email, **extra):
		pw = 'StrongPass123!456'
		data = {'email': email, 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on', **extra}
		return self.client.post(reverse('accounts:register'), data, HTTP_HOST=host, **{k: v for k, v in extra.items() if k.startswith('HTTP_')})

	def test_banan_registration_asks_no_residence_declaration_and_keeps_the_connection_country(self):
		page = self.client.get(reverse('accounts:register'), HTTP_HOST=self.BANAN)
		self.assertNotIn('confirm_residency', page.context['form'].fields)
		self.assertNotContains(page, 'confirm_residency')
		pw = 'StrongPass123!456'
		response = self.client.post(reverse('accounts:register'), {
			'email': 'b@example.com', 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on'}, HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='SA')
		self.assertEqual(response.status_code, 302)
		self.assertEqual(User.objects.get(email='b@example.com').operator_account.signup_ip_country, 'SA')   # recorded, not blocked


	@override_settings(ALLOWED_COUNTRIES=settings.ARAB_COUNTRIES)
	def test_the_instance_is_closed_to_visitors_connecting_from_outside_the_arab_countries(self):
		blocked = self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='GB')
		self.assertEqual(blocked.status_code, 403)
		self.assertNotContains(blocked, 'Arab', status_code=403)
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='QA').status_code, 200)
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='EG').status_code, 200)
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN).status_code, 200)             # no country known: passes
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='XX').status_code, 200)
		self.assertNotEqual(self.client.post('/credits/stripe/webhook/', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='IE').status_code, 403)
		self.assertNotEqual(self.client.get('/static/css/app.css', HTTP_HOST=self.BANAN, HTTP_CF_IPCOUNTRY='SA').status_code, 403)

	def test_without_a_limit_any_country_gets_in(self):
		self.assertEqual(self.client.get('/auth/login/', HTTP_HOST=self.ENJAZ, HTTP_CF_IPCOUNTRY='SA').status_code, 200)


@override_settings(ALLOWED_HOSTS=['*'], REQUIRE_EMAIL_OTP=True, OTP_RESEND_SECONDS=0)
class EmailOtpTests(TestCase):
	"""Editions that require an e-mailed code: new users and existing ones verify before using the platform; the gift comes after."""
	BANAN = 'bananplatform.com'

	def _register(self, email='otp@example.com', host=None):
		pw = 'StrongPass123!456'
		return self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on'}, HTTP_HOST=host or self.BANAN)

	def _code(self):
		import re
		from django.core import mail
		return re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)

	def test_registration_sends_a_code_gives_no_gift_yet_and_blocks_the_platform_until_verified(self):
		from django.core import mail
		from apps.credits.models import UserCredits
		response = self._register()
		self.assertRedirects(response, reverse('accounts:verify_email'), fetch_redirect_response=False)
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn('Banan Platform', mail.outbox[0].subject)
		user = User.objects.get(email='otp@example.com')
		self.assertEqual(UserCredits.objects.get(user=user).balance, 0)                      # the gift waits for the code
		self.assertRedirects(self.client.get('/', HTTP_HOST=self.BANAN), reverse('accounts:verify_email'), fetch_redirect_response=False)
		self.assertEqual(self.client.get('/terms/', HTTP_HOST=self.BANAN).status_code, 200)   # legal pages stay open

	def test_four_wrong_codes_do_not_lock_and_the_right_fifth_still_verifies(self):
		self._register()
		good = self._code()
		bad = '000000' if good != '000000' else '111111'
		for _ in range(4):
			self.assertContains(self.client.post(reverse('accounts:verify_email'), {'code': bad}, HTTP_HOST=self.BANAN), 'alert-danger')
		self.assertEqual(self.client.post(reverse('accounts:verify_email'), {'code': good}, HTTP_HOST=self.BANAN).status_code, 302)
		self.assertTrue(User.objects.get(email='otp@example.com').operator_account.email_verified_at)

	def test_the_right_code_verifies_the_account_once_and_the_gift_is_ten_riyals(self):
		from apps.credits.models import UserCredits, PointsTransaction
		self._register()
		response = self.client.post(reverse('accounts:verify_email'), {'code': self._code()}, HTTP_HOST=self.BANAN)
		self.assertRedirects(response, reverse('core:home'), fetch_redirect_response=False)
		user = User.objects.get(email='otp@example.com')
		credits = UserCredits.objects.get(user=user)
		self.assertEqual((credits.currency, credits.balance), ('QAR', 10000))
		self.assertEqual(PointsTransaction.objects.filter(user=user, action=PointsTransaction.ACTION_GIFT).count(), 1)
		self.assertEqual(self.client.get('/', HTTP_HOST=self.BANAN).status_code, 200)       # the platform is open now
		from apps.accounts import otp
		self.assertEqual(otp.check_code(user, '123456'), 'expired')                           # a used code is gone

	def test_too_many_wrong_codes_lock_the_code(self):
		self._register()
		good = self._code()
		bad = '000000' if good != '000000' else '111111'
		results = [self.client.post(reverse('accounts:verify_email'), {'code': bad}, HTTP_HOST=self.BANAN) for _ in range(5)]
		self.assertTrue(all(r.status_code == 200 for r in results))
		after = self.client.post(reverse('accounts:verify_email'), {'code': good}, HTTP_HOST=self.BANAN)
		self.assertEqual(after.status_code, 200)                                              # locked: even the right code is refused now
		self.assertFalse(User.objects.get(email='otp@example.com').operator_account.email_verified_at)

	def test_an_existing_user_must_verify_at_the_next_visit_but_a_superuser_need_not(self):
		old = User.objects.create_user('old@example.com', 'old@example.com', 'StrongPass123!456')
		self.client.force_login(old)
		self.assertRedirects(self.client.get('/', HTTP_HOST=self.BANAN), reverse('accounts:verify_email'), fetch_redirect_response=False)
		boss = User.objects.create_superuser('boss', 'boss@example.com', 'StrongPass123!456')
		self.client.force_login(boss)
		response = self.client.get('/', HTTP_HOST=self.BANAN)
		self.assertNotIn(reverse('accounts:verify_email'), response.get('Location', ''))

	@override_settings(OTP_RESEND_SECONDS=60)
	def test_asking_again_too_soon_sends_nothing(self):
		from django.core import mail
		self._register()
		self.client.post(reverse('accounts:verify_email'), {'resend': '1'}, HTTP_HOST=self.BANAN)
		self.assertEqual(len(mail.outbox), 1)

	@override_settings(REQUIRE_EMAIL_OTP=False)
	def test_an_edition_without_the_requirement_is_unchanged(self):
		self.assertEqual(self._register('free@example.com').status_code, 302)
		self.assertEqual(self.client.get('/', HTTP_HOST=self.BANAN).status_code, 200)

	def test_the_registration_page_tells_about_the_code_and_the_gift(self):
		self.client.cookies['django_language'] = 'ar'
		from apps.credits import edition
		with edition.in_currency('QAR'):
			page = self.client.get(reverse('accounts:register'), HTTP_HOST=self.BANAN).content.decode()
		self.assertIn('10 QAR', page)
		self.assertIn('رمز تحقق', page)


@override_settings(ALLOWED_HOSTS=['*'])
class BrandInPrintedDocumentsTests(TestCase):
	"""Reports and documents printed for a Banan user say Banan, never Enjaz; Enjaz users keep their wording."""

	def _user(self, key, email):
		from apps.accounts.models import OperatorAccount
		user = User.objects.create_user(email, email, 'StrongPass123!456')
		OperatorAccount.objects.update_or_create(user=user, defaults={'country': 'QA', 'operator': key})
		return user



	def test_the_summary_design_eyebrow_names_the_edition(self):
		from types import SimpleNamespace
		from apps.summarizer import services
		job = SimpleNamespace(output_lang='ar', user=self._user('banan', 'sum@example.com'), original_filename='x.pdf',
		                      created_at=__import__('datetime').datetime(2026, 11, 27))
		from unittest import mock
		with mock.patch.object(services, '_body_html', lambda j: '<p>x</p>'):
			design = services.premium_design(job)
		self.assertIn('منصة بنان', design['html'])
		self.assertNotIn('Enjaz', design['html'])


@override_settings(ALLOWED_HOSTS=['*'], REQUIRE_EMAIL_OTP=True, OTP_RESEND_SECONDS=0)
class DesignedMailAndLanguageTests(TestCase):
	"""The OTP and reset mails are designed HTML in the edition's look, and follow the user's language."""

	def _register_in(self, lang, email):
		pw = 'StrongPass123!456'
		self.client.cookies['django_language'] = lang
		self.client.post(reverse('accounts:register'), {
			'email': email, 'password': pw, 'password_confirm': pw, 'country': 'QA', 'accept_terms': 'on'}, HTTP_HOST='bananplatform.com')

	def test_the_code_mail_is_html_in_arabic_with_the_brand_the_gift_and_rtl(self):
		from django.core import mail
		self._register_in('ar', 'ar-otp@example.com')
		message = mail.outbox[-1]
		html = message.alternatives[0][0]
		self.assertIn('رمز التحقق', message.subject)
		self.assertIn('dir="rtl"', html)
		self.assertIn('lang="ar"', html)
		self.assertIn('منصة بنان', html)
		self.assertIn('#132539', html)                                  # Banan's navy
		self.assertIn('img/brand/banan/mark-white', html)               # its logo, as an absolute URL
		self.assertIn('http://bananplatform.com', html)
		self.assertIn('10 QAR', html)                                   # the welcome gift
		self.assertNotIn('ENJAZ', html.upper().replace('ENJAZ TECHNOLOGY', ''))
		code = message.body.split(':')[1].split()[0]
		self.assertIn(code, html)

	def test_the_code_mail_follows_an_english_user(self):
		from django.core import mail
		self._register_in('en', 'en-otp@example.com')
		message = mail.outbox[-1]
		html = message.alternatives[0][0]
		self.assertIn('verification code', message.subject)
		self.assertIn('dir="ltr"', html)
		self.assertIn('Verify your email', html)
		self.assertIn('welcome gift', html)

	def test_the_reset_mail_is_in_the_users_language_and_the_brand(self):
		from django.core import mail
		user = User.objects.create_user('rst@example.com', 'rst@example.com', 'StrongPass123!456')
		from apps.accounts.models import OperatorAccount
		OperatorAccount.objects.create(user=user, country='QA', operator='banan')
		self.client.cookies['django_language'] = 'ar'
		self.client.post(reverse('accounts:password_reset'), {'email': 'rst@example.com'}, HTTP_HOST='bananplatform.com')
		message = mail.outbox[-1]
		html = message.alternatives[0][0]
		self.assertIn('إعادة تعيين كلمة المرور', message.subject)
		self.assertIn('طلبتَ إعادة تعيين', message.body)
		self.assertIn('dir="rtl"', html)
		self.assertIn('منصة بنان', html)


class ProfilePageTests(TestCase):
	"""The user's own page: details, top-up history and service history, never anyone else's and never provider costs."""

	def setUp(self):
		from apps.credits.models import PointsTransaction, TopUp
		from apps.credits.utils import get_or_create_credits
		self.PT, self.TopUp = PointsTransaction, TopUp
		self.user = User.objects.create_user(username='me@example.com', email='me@example.com', password='StrongPass123!456', first_name='Sara', last_name='Ali')
		self.other = User.objects.create_user(username='them@example.com', email='them@example.com', password='StrongPass123!456')
		for u in (self.user, self.other):
			get_or_create_credits(u)
		self.client.force_login(self.user)

	def _page(self, **params):
		return self.client.get(reverse('accounts:profile'), params)

	def test_login_is_required(self):
		self.client.logout()
		response = self.client.get(reverse('accounts:profile'))
		self.assertEqual(response.status_code, 302)
		self.assertIn(reverse('accounts:login'), response['Location'])

	def test_shows_the_users_details(self):
		html = self._page().content.decode()
		self.assertIn('Sara Ali', html)
		self.assertIn('me@example.com', html)
		self.assertNotIn('them@example.com', html)

	def test_top_up_history_has_payments_and_gifts_of_this_user_only(self):
		self.TopUp.objects.create(user=self.user, stripe_session_id='cs_mine', amount_cents=500, points=5000, status='paid')
		self.TopUp.objects.create(user=self.other, stripe_session_id='cs_theirs', amount_cents=2500, points=25000, status='paid')
		self.PT.objects.create(user=self.user, delta=1000, action=self.PT.ACTION_ADMIN_GRANT, description='manual')
		rows = self._page().context['topups'].object_list
		self.assertEqual(sorted({r['kind'] for r in rows} & {'payment', 'admin_grant'}), ['admin_grant', 'payment'])
		self.assertEqual([r['paid'] for r in rows if r['kind'] == 'payment'], ['5.00 USD'])
		self.assertNotIn('25.00', ''.join(r['paid'] for r in rows))

	def test_service_history_has_charges_and_refunds_not_top_ups(self):
		self.PT.objects.create(user=self.user, delta=-30, action=self.PT.ACTION_AI_SERVICE, service_key='summarize', description='Summary')
		self.PT.objects.create(user=self.user, delta=30, action=self.PT.ACTION_REFUND, service_key='summarize', description='Failed run')
		self.PT.objects.create(user=self.user, delta=1000, action=self.PT.ACTION_ADMIN_GRANT)
		self.PT.objects.create(user=self.other, delta=-99, action=self.PT.ACTION_AI_SERVICE, service_key='ocr')
		rows = self._page().context['services'].object_list
		self.assertEqual(sorted((r['points'], r['refund']) for r in rows), [(-30, False), (30, True)])
		self.assertEqual(len(rows), 2)

	def test_each_list_is_paged(self):
		for i in range(25):
			self.PT.objects.create(user=self.user, delta=-1, action=self.PT.ACTION_AI_SERVICE, service_key='summarize')
		page = self._page()
		self.assertEqual(len(page.context['services'].object_list), 10)
		self.assertEqual(len(self._page(services=3).context['services'].object_list), 5)
		self.assertContains(page, 'pf-pager')                      # the pager is there for the top-ups too, even with one page

	def test_empty_states_and_navbar_link(self):
		html = self.client.get('/').content.decode()
		self.assertIn(reverse('accounts:profile'), html)
		page = self._page().content.decode()
		self.assertIn('No services used yet', page)

	def test_the_technical_service_label_is_not_shown(self):
		self.PT.objects.create(user=self.user, delta=-30, action=self.PT.ACTION_AI_SERVICE, service_key='summarize', description='AI service: summarize')
		self.assertEqual([r['note'] for r in self._page().context['services'].object_list], [''])
