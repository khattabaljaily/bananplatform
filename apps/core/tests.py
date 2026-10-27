from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from apps.accounts.models import AuditLog


User = get_user_model()


class ActivityCenterTests(TestCase):
	def setUp(self):
		self.client = Client()
		self.admin = User.objects.create_superuser(username='admin', email='admin@example.com', password='StrongPass123!456')
		self.user_a = User.objects.create_user(username='alpha', email='alpha@example.com', password='StrongPass123!456')
		self.user_b = User.objects.create_user(username='bravo', email='bravo@example.com', password='StrongPass123!456')
		self.client.force_login(self.admin)

		AuditLog.objects.create(user=self.user_a, action=AuditLog.LOGIN_SUCCESS, details='Alpha login')
		AuditLog.objects.create(user=self.user_a, action=AuditLog.USER_ACTIVITY, path='/translate/', method='GET', details='View: translator:translate')
		AuditLog.objects.create(user=self.user_b, action=AuditLog.USER_ACTIVITY, path='/summarize/', method='POST', details='View: summarizer:summarize')

	def test_activity_center_lists_users(self):
		response = self.client.get('/dashboard/activity/')

		self.assertEqual(response.status_code, 200)
		self.assertGreaterEqual(len(response.context['activity_users']), 2)

	def test_users_are_ordered_by_their_latest_activity_date_and_time_and_those_without_activity_come_last(self):
		from datetime import timedelta
		from django.utils import timezone
		now = timezone.now()
		a_logs = AuditLog.objects.filter(user=self.user_a)
		a_logs.update(timestamp=now - timedelta(days=2))
		AuditLog.objects.filter(user=self.user_b).update(timestamp=now - timedelta(minutes=5))        # newer, with fewer events
		quiet = User.objects.create_user(username='charlie', email='charlie@example.com', password='StrongPass123!456')
		response = self.client.get('/dashboard/activity/')
		names = [row['username'] for row in response.context['activity_users']]
		self.assertEqual(names[:2], ['bravo', 'alpha'])                       # not by number of events (alpha has 2, bravo 1)
		self.assertEqual(set(names[2:]), {'admin', 'charlie'})                # no activity: last
		# the same minute: the busier user comes first, then the name
		AuditLog.objects.filter(user=self.user_a).update(timestamp=now - timedelta(minutes=5))
		names = [row['username'] for row in self.client.get('/dashboard/activity/').context['activity_users']]
		self.assertEqual([n for n in names if n in ('alpha', 'bravo')], ['alpha', 'bravo'])     # (the admin's own visit is logged, so admin is on top)
		self.assertTrue(quiet.pk)

	def test_the_list_is_paginated_like_users_and_balances_and_keeps_the_search(self):
		from datetime import timedelta
		from django.utils import timezone
		now = timezone.now()
		for i in range(30):
			u = User.objects.create_user(username=f'zed{i:02d}', email=f'zed{i:02d}@example.com', password='StrongPass123!456')
			log = AuditLog.objects.create(user=u, action=AuditLog.USER_ACTIVITY, details='x')
			AuditLog.objects.filter(pk=log.pk).update(timestamp=now - timedelta(minutes=i))
		first = self.client.get('/dashboard/activity/')
		self.assertEqual(len(first.context['activity_users']), 25)
		self.assertEqual(first.context['page_obj'].paginator.num_pages, 2)    # 30 + admin + alpha + bravo = 33 people
		self.assertEqual(first.context['activity_users'][0]['username'], 'zed00')      # the newest event first
		self.assertContains(first, 'page=2')
		self.assertContains(first, '1–25')
		second = self.client.get('/dashboard/activity/?page=2')
		self.assertEqual(len(second.context['activity_users']), 8)
		self.assertContains(second, '26–33')
		self.assertEqual(self.client.get('/dashboard/activity/?page=99').context['page_obj'].number, 2)   # out of range: the last page
		searched = self.client.get('/dashboard/activity/?q=zed')
		self.assertEqual(searched.context['page_obj'].paginator.count, 30)
		self.assertContains(searched, 'q=zed&page=2')                       # the search is kept in the page links
		self.assertEqual(len(self.client.get('/dashboard/activity/?q=alpha').context['activity_users']), 1)
		self.assertNotContains(self.client.get('/dashboard/activity/?q=alpha'), 'page=2')      # one page: no pager

	def test_activity_timeline_shows_selected_user_logs(self):
		response = self.client.get(f'/dashboard/activity/{self.user_a.pk}/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['timeline_user'].pk, self.user_a.pk)
		self.assertEqual(response.context['timeline_user_logs'][0].user_id, self.user_a.pk)


# ── Private files and document retention ──────────────────────────────────
import os
import shutil
import tempfile
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone


class _MediaTestCase(TestCase):
	def setUp(self):
		self.media = tempfile.mkdtemp()
		self._override = override_settings(MEDIA_ROOT=self.media)
		self._override.enable()
		self.user = User.objects.create_user(username='owner', email='owner@example.com', password='StrongPass123!456')
		self.other = User.objects.create_user(username='other', email='other@example.com', password='StrongPass123!456')

	def tearDown(self):
		self._override.disable()
		shutil.rmtree(self.media, ignore_errors=True)


class PrivateMediaTests(_MediaTestCase):
	def test_media_folder_is_not_served(self):
		from apps.pdf_cleaner.models import PDFCleanerJob
		job = PDFCleanerJob.objects.create(user=self.user, input_file=ContentFile(b'%PDF', name='a.pdf'), status='complete')
		job.output_docx.save('a_cleaned.docx', ContentFile(b'docx'), save=True)
		self.client.force_login(self.other)
		self.assertNotEqual(self.client.get('/media/' + job.output_docx.name).status_code, 200)
		self.client.logout()
		self.assertNotEqual(self.client.get('/media/' + job.input_file.name).status_code, 200)

	def test_word_download_is_for_the_owner_only(self):
		from apps.pdf_cleaner.models import PDFCleanerJob
		job = PDFCleanerJob.objects.create(user=self.user, input_file=ContentFile(b'%PDF', name='Report.pdf'), status='complete')
		job.output_docx.save('Report_cleaned.docx', ContentFile(b'docx'), save=True)
		url = reverse('pdf_cleaner:download', args=[job.pk])
		self.client.force_login(self.other)
		self.assertEqual(self.client.get(url).status_code, 404)
		self.client.force_login(self.user)
		r = self.client.get(url)
		self.assertEqual(r.status_code, 200)
		self.assertIn('Report.docx', r['Content-Disposition'])

	def test_resume_photo_is_shown_to_the_owner_or_when_the_resume_is_public(self):
		from apps.cv_builder.models import PersonalInfo, Resume
		resume = Resume.objects.create(user=self.user, title='CV')
		personal = PersonalInfo.objects.create(resume=resume, full_name='A')
		personal.photo.save('me.jpg', ContentFile(b'\xff\xd8jpeg'), save=True)
		own_url = reverse('cv_builder:resume_photo', args=[resume.pk])
		public_url = reverse('cv_builder:public_resume_photo', args=[resume.slug])
		self.client.force_login(self.other)
		self.assertEqual(self.client.get(own_url).status_code, 404)
		self.client.logout()
		self.assertEqual(self.client.get(public_url).status_code, 404)            # not public yet
		Resume.objects.filter(pk=resume.pk).update(is_public=True)
		self.assertEqual(self.client.get(public_url).status_code, 200)
		self.client.force_login(self.user)
		self.assertEqual(self.client.get(own_url).status_code, 200)


@override_settings(DOCUMENT_RETENTION_DAYS=7)
class RetentionTests(_MediaTestCase):
	def _age(self, obj, days):
		type(obj).objects.filter(pk=obj.pk).update(created_at=timezone.now() - timedelta(days=days))

	def test_documents_older_than_a_week_are_deleted_with_their_files(self):
		from apps.cv_analyzer.models import CvAnalysis
		from apps.cv_builder.models import SourceDocument
		from apps.ocr_tools.models import OCRJob
		from apps.summarizer.models import Summary
		from apps.translator.models import Translation

		old_ocr = OCRJob.objects.create(user=self.user, input_file=ContentFile(b'img', name='passport.png'), extracted_text='secret')
		old_ocr.output_txt.save('ocr.txt', ContentFile(b'secret'), save=True)
		new_ocr = OCRJob.objects.create(user=self.user, input_file=ContentFile(b'img', name='new.png'))
		old_tr = Translation.objects.create(user=self.user, original_filename='a.docx', source_lang='en', target_lang='ar', original_text='x')
		old_sum = Summary.objects.create(user=self.user, original_filename='a.pdf', original_text='x')
		old_cv = CvAnalysis.objects.create(user=self.user, original_filename='cv.pdf', original_text='x')
		src = SourceDocument.objects.create(user=self.user, original_name='id.pdf', extracted_text='raw',
		                                    file=ContentFile(b'%PDF', name='id.pdf'))
		for obj in (old_ocr, old_tr, old_sum, old_cv, src):
			self._age(obj, 8)
		self._age(new_ocr, 6)
		ocr_files = [os.path.join(self.media, old_ocr.input_file.name), os.path.join(self.media, old_ocr.output_txt.name)]

		call_command('purge_documents', stdout=open(os.devnull, 'w'))

		self.assertFalse(OCRJob.objects.filter(pk=old_ocr.pk).exists())
		self.assertTrue(OCRJob.objects.filter(pk=new_ocr.pk).exists())              # 6 days old: kept
		self.assertFalse(any(os.path.exists(p) for p in ocr_files))
		self.assertTrue(os.path.exists(os.path.join(self.media, new_ocr.input_file.name)))
		for model, obj in ((Translation, old_tr), (Summary, old_sum), (CvAnalysis, old_cv)):
			self.assertFalse(model.objects.filter(pk=obj.pk).exists(), model.__name__)
		src.refresh_from_db()
		self.assertIsNotNone(src.file_deleted_at)                                     # resume data kept, file gone
		self.assertEqual(src.extracted_text, '')

	def test_leftover_files_in_upload_folders_are_swept(self):
		stray = os.path.join(self.media, 'ocr_inputs', '2026', '01', '01', 'old.png')
		recent = os.path.join(self.media, 'ocr_inputs', '2026', '01', '02', 'recent.png')
		photo = os.path.join(self.media, 'cv_photos', 'me.jpg')
		for path in (stray, recent, photo):
			os.makedirs(os.path.dirname(path), exist_ok=True)
			open(path, 'wb').close()
		week_ago = (timezone.now() - timedelta(days=8)).timestamp()
		os.utime(stray, (week_ago, week_ago))
		os.utime(photo, (week_ago, week_ago))
		call_command('purge_documents', stdout=open(os.devnull, 'w'))
		self.assertFalse(os.path.exists(stray))
		self.assertTrue(os.path.exists(recent))
		self.assertTrue(os.path.exists(photo))                                         # resume photos are not documents

	def test_clearing_history_deletes_the_files(self):
		from apps.ocr_tools.models import OCRJob
		job = OCRJob.objects.create(user=self.user, input_file=ContentFile(b'img', name='scan.png'))
		path = os.path.join(self.media, job.input_file.name)
		self.client.force_login(self.user)
		self.client.post(reverse('ocr_tools:clear_history'))
		self.assertFalse(os.path.exists(path))


class PublicHomeTests(TestCase):
    def test_visitor_sees_general_pages_with_navbar(self):
        for url in ('/', '/about/', '/contact/', '/terms/', '/privacy/', '/refund-policy/'):
            with self.subTest(url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, 'id="appNavbar"')
                self.assertContains(page, reverse('accounts:login'))
                self.assertContains(page, 'name="language"')

    def test_visitor_is_sent_to_login_for_every_service(self):
        for url in ('/cv/', '/contracts/', '/translate/', '/summarize/', '/compare/', '/car-compare/',
                    '/ocr/', '/pdf-cleaner/', '/cv-analyze/', '/credits/', '/dashboard/'):
            with self.subTest(url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertTrue(r['Location'].startswith(reverse('accounts:login')))

    def test_member_sees_navbar(self):
        self.client.force_login(get_user_model().objects.create_user('member', password='x'))
        self.assertContains(self.client.get('/'), 'id="appNavbar"')


class LoginShowcaseTests(TestCase):
    def test_login_page_shows_the_services_and_facts_in_both_languages(self):
        for lang, service, fact in (('en', 'Contract Generator', 'deleted automatically after 7 days'),
                                    ('ar', 'العقود', 'تُحذف ملفاتك تلقائياً بعد 7 أيام')):
            self.client.cookies['django_language'] = lang
            page = self.client.get(reverse('accounts:login'))
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, 'class="auth-showcase"')
            self.assertContains(page, service)
            self.assertContains(page, fact)
            self.assertContains(page, 'name="password"')


class PwaTests(TestCase):
    """The installable-app files are public (they load before sign-in) and never cache private pages."""

    def test_manifest_is_public_and_complete(self):
        r = self.client.get('/manifest.webmanifest')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/manifest+json')
        data = r.json()
        self.assertEqual(data['display'], 'standalone')
        self.assertEqual(data['start_url'], '/')
        sizes = {(i['sizes'], i['purpose']) for i in data['icons']}
        self.assertIn(('192x192', 'any'), sizes)
        self.assertIn(('512x512', 'maskable'), sizes)

    def test_service_worker_is_public_root_scoped_and_not_cached_by_the_browser(self):
        r = self.client.get('/sw.js')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/javascript')
        self.assertEqual(r['Service-Worker-Allowed'], '/')
        self.assertIn('no-cache', r['Cache-Control'])
        body = r.content.decode()
        self.assertIn("req.method !== 'GET'", body)                 # forms, uploads and payments untouched
        self.assertIn("startsWith('/static/')", body)               # only static files are stored

    def test_offline_page_is_public(self):
        self.assertContains(self.client.get('/offline/'), 'You are offline')

    def test_pages_link_the_manifest_and_register_the_worker(self):
        html = self.client.get('/').content.decode()
        self.assertIn('rel="manifest"', html)
        self.assertIn("register('/sw.js'", html)


class InstallModalTests(TestCase):
    def test_install_modal_is_in_the_page_and_translated(self):
        html = self.client.get('/').content.decode()
        for needle in ('id="installModal"', 'installModalYes', 'installPromptDismissedAt'):
            self.assertIn(needle, html)
        self.client.cookies['django_language'] = 'ar'
        self.assertContains(self.client.get('/'), 'ثبّت إنجاز على جوالك')


class AdminUsersFilterTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from apps.credits.models import TopUp, UserCredits
        User = get_user_model()
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'pw-12345-x')
        self.a = User.objects.create_user('alice', 'a@example.com', 'pw-12345-x')
        self.b = User.objects.create_user('bob', 'b@example.com', 'pw-12345-x')
        self.c = User.objects.create_user('carol', 'c@example.com', 'pw-12345-x')
        UserCredits.objects.filter(user=self.a).update(balance=5000)
        UserCredits.objects.filter(user__in=[self.admin, self.b]).update(balance=0)
        UserCredits.objects.filter(user=self.c).update(balance=50, is_exempt=True)
        TopUp.objects.create(user=self.a, stripe_session_id='cs_x', amount_cents=500, points=5000, status='paid')
        self.client.force_login(self.admin)

    def names(self, **params):
        r = self.client.get('/dashboard/users/', params)
        self.assertEqual(r.status_code, 200)
        return [i['user'].username for i in r.context['users_with_credits']]

    def test_default_order_is_newest_user_first(self):
        self.assertEqual(self.names()[:3], ['carol', 'bob', 'alice'])

    def test_sorting_options(self):
        self.assertEqual(self.names(sort='oldest')[:2], ['boss', 'alice'])
        self.assertEqual(self.names(sort='balance_high')[0], 'alice')
        self.assertEqual(self.names(sort='name')[:2], ['alice', 'bob'])

    def test_balance_exempt_and_payment_filters(self):
        self.assertEqual(self.names(balance='has'), ['alice'])
        self.assertEqual(self.names(balance='low'), ['carol'])
        self.assertNotIn('alice', self.names(balance='empty'))
        self.assertIn('bob', self.names(balance='empty'))
        self.assertEqual(self.names(exempt='yes'), ['carol'])
        self.assertNotIn('carol', self.names(exempt='no'))
        self.assertEqual(self.names(paid='yes'), ['alice'])
        self.assertNotIn('alice', self.names(paid='no'))

    def test_filters_combine_with_search_and_bad_dates_are_ignored(self):
        self.assertEqual(self.names(q='a', balance='has'), ['alice'])
        self.assertEqual(len(self.names(**{'from': 'not-a-date'})), 4)
        self.assertEqual(self.names(**{'from': '2999-01-01'}), [])

    def test_pagination_links_keep_the_filters(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        for i in range(30):
            User.objects.create_user(f'u{i}', f'u{i}@example.com', 'pw-12345-x')
        html = self.client.get('/dashboard/users/', {'sort': 'oldest'}).content.decode()
        self.assertIn('sort=oldest&page=2', html)
