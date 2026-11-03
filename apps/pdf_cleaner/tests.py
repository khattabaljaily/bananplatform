import io
import shutil
import tempfile
import zipfile
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.credits.models import UserCredits
from apps.credits.tests import make_user
from apps.credits.utils import get_service_cost
from apps.translator.tests import FakeClaude, pdf_upload

from .models import PDFCleanerJob

from enjaz_docai.pricing import estimate_tokens  # noqa: E402

# The price of a document is answered first and charged once the customer confirms it; these tests are about what
# happens after that, so they confirm at once. The confirmation itself is tested in apps/credits/tests_docai.py.
_AUTO_CONFIRM = mock.patch('apps.credits.docai_bridge.confirmed', return_value=True)


_NO_NETWORK = mock.patch('apps.credits.docai_bridge.count_tokens', side_effect=estimate_tokens)   # never the network in tests


def setUpModule():
    _AUTO_CONFIRM.start()
    _NO_NETWORK.start()


def tearDownModule():
    _AUTO_CONFIRM.stop()
    _NO_NETWORK.stop()

DESIGN_HTML = ('<style>.top{display:flex;justify-content:space-between;border-bottom:3px solid #f0a820;padding-bottom:4mm}'
               'h1{font-size:24pt;color:#1c1733}.band{background-color:#1e3a8a;color:#ffffff;padding:4mm}</style>'
               '<div class="top"><span>2026-10-27</span><b>Logo</b></div><h1>Client Plan</h1>'
               '<div class="band">Total: 1,200 USD</div><ul><li>First item</li></ul>')


def balance(user):
    return UserCredits.objects.get(user=user).balance


@override_settings(ANTHROPIC_API_KEY='k', TRANSLATE_PREMIUM_WORKERS=1, RQ_REDIS_URL='')
class PremiumCleanerTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        self.user = make_user('pc', balance=100000)
        self.client.force_login(self.user)
        self.url = reverse('pdf_cleaner:clean')

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _post(self, pages=2, quality='premium'):
        return self.client.post(self.url, {'document': pdf_upload(pages), 'quality': quality}).json()

    def _run(self, pk, chat):
        from .tasks import run_clean
        PDFCleanerJob.objects.filter(pk=pk).update(status='processing')
        with mock.patch('apps.core.pagedesign.claude.chat', chat):
            run_clean(pk)
        return PDFCleanerJob.objects.get(pk=pk)

    def test_premium_is_charged_its_quote_by_the_page_and_ranks_above_standard(self):
        from apps.credits import docai_bridge
        before = balance(self.user)
        body = self._post(3)
        self.assertTrue(body['ok'], body)
        quote = lambda key, pages: docai_bridge.quote(key, docai_bridge.size_of_pdf(pdf_upload(pages).read()))['points']   # noqa: E731
        self.assertEqual(before - balance(self.user), quote('pdf_cleaner_premium', 3))
        self.assertGreater(quote('pdf_cleaner_premium', 3), 2 * quote('pdf_cleaner_premium', 1))
        self.assertGreater(quote('pdf_cleaner_premium', 3), quote('pdf_to_word_cleaner', 3))
        self.assertGreater(get_service_cost('pdf_cleaner_premium'), get_service_cost('pdf_to_word_cleaner'))
        job = PDFCleanerJob.objects.get(pk=body['pk'])
        self.assertEqual((job.quality, job.page_count, job.service_key), ('premium', 3, 'pdf_cleaner_premium'))

    @override_settings(ANTHROPIC_API_KEY='')
    def test_premium_needs_the_key_and_a_limited_page_count(self):
        self.assertFalse(self._post(1)['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_too_many_pages_are_refused_before_charging(self):
        self.assertFalse(self._post(11)['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_premium_builds_a_design_word_file_and_a_preview(self):
        body = self._post(2)
        chat = FakeClaude(html=DESIGN_HTML)
        job = self._run(body['pk'], chat)
        self.assertEqual(job.status, 'complete', job.error_message)
        self.assertEqual(len(chat.calls), 4)                                   # build + review per page, no glossary
        self.assertTrue(all(c['service_key'] == 'pdf_cleaner_premium' and c['effort'] == 'high' for c in chat.calls))
        self.assertTrue(job.output_pdf and job.output_docx)
        # the prompt copies, it never translates
        from . import services
        system = services._page_rules(210, 297, False)
        self.assertIn('never translate', system)
        self.assertIn('exactly', system)
        self.assertEqual(sorted({c['service_key'] for c in chat.calls}), ['pdf_cleaner_premium'])
        self.assertNotIn('translated from', chat.calls and system)
        # the Word file carries the design
        r = self.client.get(reverse('pdf_cleaner:download', args=[body['pk']]))
        xml = zipfile.ZipFile(io.BytesIO(r.content)).read('word/document.xml').decode()
        self.assertIn('F0A820', xml.upper())
        self.assertIn('1E3A8A', xml.upper())
        self.assertIn('Client Plan', xml)
        self.assertEqual(xml.count('<w:sectPr'), 2)                            # one section per page
        # the result page embeds the preview PDF
        page = self.client.get(reverse('pdf_cleaner:result', args=[body['pk']])).content.decode()
        self.assertIn(reverse('pdf_cleaner:preview', args=[body['pk']]), page)
        p = self.client.get(reverse('pdf_cleaner:preview', args=[body['pk']]))
        self.assertEqual((p.status_code, p['Content-Type'], p['X-Frame-Options']), (200, 'application/pdf', 'SAMEORIGIN'))
        import fitz
        self.assertEqual(len(fitz.open(stream=p.content, filetype='pdf')), 2)
        self.client.force_login(make_user('stranger'))
        self.assertEqual(self.client.get(reverse('pdf_cleaner:preview', args=[body['pk']])).status_code, 404)

    def test_a_failed_page_fails_the_whole_job_and_refunds(self):
        body = self._post(2)
        bad = lambda *a, **k: {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': 'busy', 'code': 'http_429'}
        job = self._run(body['pk'], bad)
        self.assertEqual(job.status, 'failed')
        self.assertEqual(balance(self.user), 100000)

    def test_arabic_pages_are_rebuilt_right_to_left(self):
        from . import services
        page = {'index': 0, 'jpeg': b'x', 'text': 'خطة العميل', 'w_mm': 210, 'h_mm': 297}
        chat = FakeClaude(html='<h1>خطة العميل</h1>')
        with mock.patch('apps.core.pagedesign.claude.chat', chat):
            r = services._clean_page(page, b'')
        self.assertTrue(r['ok'])
        self.assertEqual((r['parts']['lang'], r['parts']['dir']), ('ar', 'rtl'))
        self.assertIn('right-to-left', services._page_rules(210, 297, True))
        self.assertIn('left-to-right', services._page_rules(210, 297, False))

    def test_background_status_is_polled_and_owner_only(self):
        body = self._post(1)
        PDFCleanerJob.objects.filter(pk=body['pk']).update(status='processing')
        self.assertFalse(self.client.get(reverse('pdf_cleaner:status', args=[body['pk']])).json()['done'])
        page = self.client.get(reverse('pdf_cleaner:result', args=[body['pk']])).content.decode()
        self.assertIn(reverse('pdf_cleaner:status', args=[body['pk']]), page)
        self.client.force_login(make_user('other'))
        self.assertEqual(self.client.get(reverse('pdf_cleaner:status', args=[body['pk']])).status_code, 404)

    def test_standard_conversion_runs_in_the_worker_too(self):
        body = self._post(1, quality='standard')
        self.assertTrue(body['ok'])
        job = PDFCleanerJob.objects.get(pk=body['pk'])
        self.assertEqual(100000 - balance(self.user), job.credits_used)
        with mock.patch('apps.pdf_cleaner.services.clean_pdf_to_docx',
                        return_value={'ok': True, 'docx_bytes': b'docx', 'extracted_chars': 12}):
            r = self.client.post(reverse('pdf_cleaner:do_clean', args=[body['pk']])).json()
        self.assertEqual((r['ok'], r['done'], r['status']), (True, True, 'complete'))     # no worker in tests: run inline
        job.refresh_from_db()
        self.assertEqual((job.status, job.quality, bool(job.output_pdf), job.extracted_chars), ('complete', 'standard', False, 12))

    def test_standard_conversion_failure_is_refunded(self):
        body = self._post(1, quality='standard')
        with mock.patch('apps.pdf_cleaner.services.clean_pdf_to_docx', return_value={'ok': False, 'error': 'boom'}):
            r = self.client.post(reverse('pdf_cleaner:do_clean', args=[body['pk']])).json()
        self.assertFalse(r['ok'])
        self.assertEqual(balance(self.user), 100000)


class UploaderPageTests(TestCase):
    @override_settings(ANTHROPIC_API_KEY='k')
    def test_upload_page_has_the_shared_drop_zone_and_both_tiers(self):
        self.client.force_login(make_user('up', balance=1000))
        page = self.client.get(reverse('pdf_cleaner:clean')).content.decode()
        self.assertIn('id="dropZone"', page)                      # same uploader as the translator and summarizer
        self.assertIn('id="pdfFile"', page)
        self.assertIn('accept=".pdf,application/pdf"', page)
        self.assertEqual(page.count('name="quality"'), 2)
