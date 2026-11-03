from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.credits.models import UserCredits
from apps.credits.tests import docx_upload, make_user
from apps.credits.utils import get_service_cost

from .models import Translation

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

OK = {'ok': True, 'content': 'مرحبا', 'error': None}
BAD = {'ok': False, 'content': '', 'error': 'boom'}


def balance(user):
    return UserCredits.objects.get(user=user).balance


@override_settings(DEEPSEEK_API_KEY='k', RQ_REDIS_URL='redis://example.invalid:6379/0')
class BackgroundTranslationTests(TestCase):
    """With a worker configured, do_translate queues the job and returns at once; the page polls `status`."""

    def setUp(self):
        self.user = make_user('tr', balance=1000)
        self.client.force_login(self.user)

    def _start(self):
        r = self.client.post(reverse('translator:translate'),
                             {'document': docx_upload('hello world ' * 20), 'source_lang': 'en', 'target_lang': 'ar'})
        pk = r.json()['pk']
        with mock.patch('apps.core.jobs.queue') as queue:
            body = self.client.post(reverse('translator:do_translate', args=[pk])).json()
        return pk, body, queue

    def _status(self, pk):
        return self.client.get(reverse('translator:status', args=[pk])).json()

    def _work(self, pk, result):
        from .tasks import run_translation
        with mock.patch('apps.translator.services.translate_document', return_value=result):
            run_translation(pk)

    def test_job_is_queued_then_finished_by_the_worker(self):
        pk, body, queue = self._start()
        queue.return_value.enqueue.assert_called_once()
        self.assertEqual((body['ok'], body['done'], body['status']), (True, False, 'processing'))
        self.assertFalse(self._status(pk)['done'])
        self._work(pk, OK)
        status = self._status(pk)
        self.assertEqual((status['ok'], status['done'], status['status']), (True, True, 'complete'))
        self.assertEqual(Translation.objects.get(pk=pk).translated_text, 'مرحبا')
        self.assertEqual(balance(self.user), 1000 - Translation.objects.get(pk=pk).credits_used)

    def test_failed_job_is_refunded_and_reports_its_error(self):
        pk, _, _ = self._start()
        self._work(pk, BAD)
        status = self._status(pk)
        self.assertEqual((status['ok'], status['done'], status['error']), (False, True, 'boom'))
        self.assertEqual(balance(self.user), 1000)

    def test_a_job_cannot_be_started_or_run_twice(self):
        pk, _, _ = self._start()
        self.assertEqual(self.client.post(reverse('translator:do_translate', args=[pk])).status_code, 404)
        self._work(pk, OK)
        self._work(pk, BAD)                                   # a duplicate delivery does nothing
        self.assertEqual(Translation.objects.get(pk=pk).status, 'complete')
        self.assertEqual(balance(self.user), 1000 - Translation.objects.get(pk=pk).credits_used)

    def test_a_lost_job_is_failed_and_refunded_once(self):
        pk, _, _ = self._start()
        Translation.objects.filter(pk=pk).update(started_at=timezone.now() - timedelta(minutes=25))
        self.assertEqual(self._status(pk)['status'], 'failed')
        self.assertEqual(self._status(pk)['status'], 'failed')
        self.assertEqual(balance(self.user), 1000)            # refunded once, not twice
        self._work(pk, OK)                                    # the worker waking up late changes nothing
        self.assertEqual(Translation.objects.get(pk=pk).status, 'failed')

    def test_redis_down_runs_the_job_in_the_request(self):
        r = self.client.post(reverse('translator:translate'),
                             {'document': docx_upload('hello world ' * 20), 'source_lang': 'en', 'target_lang': 'ar'})
        pk = r.json()['pk']
        with mock.patch('apps.core.jobs.queue', side_effect=ConnectionError('down')), \
             mock.patch('apps.translator.services.translate_document', return_value=OK):
            body = self.client.post(reverse('translator:do_translate', args=[pk])).json()
        self.assertEqual((body['ok'], body['done']), (True, True))

    def test_status_is_only_for_the_owner(self):
        pk, _, _ = self._start()
        self.client.force_login(make_user('other'))
        self.assertEqual(self.client.get(reverse('translator:status', args=[pk])).status_code, 404)

    def test_result_page_waits_for_a_running_job(self):
        pk, _, _ = self._start()
        page = self.client.get(reverse('translator:result', args=[pk])).content.decode()
        self.assertIn(reverse('translator:status', args=[pk]), page)


# ───────────────────────── quality tiers (formatted PDF, premium) ─────────────────────────
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.credits import limits, pricing
from apps.credits.models import AIUsage, ServiceCost


def pdf_upload(pages=2, name='doc.pdf'):
    import fitz
    doc = fitz.open()
    for i in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 100), f'Page {i + 1} hello world')
    return SimpleUploadedFile(name, doc.tobytes(), content_type='application/pdf')


class FakeClaude:
    """Stands in for apps.credits.claude.chat."""
    def __init__(self, html='<html><head><style>p{color:#c00}</style></head><body><p>مرحبا</p></body></html>'):
        self.html, self.calls = html, []

    def __call__(self, system, user, **kw):
        self.calls.append(kw)
        return {'ok': True, 'content': self.html, 'tokens': 10, 'finish': 'end_turn', 'error': None}


@override_settings(ANTHROPIC_API_KEY='k', TRANSLATE_PREMIUM_WORKERS=1, RQ_REDIS_URL='')
class QualityTierTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        self.user = make_user('tiers', balance=100000)
        self.client.force_login(self.user)
        self.url = reverse('translator:translate')

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _post(self, document, quality, **extra):
        return self.client.post(self.url, {'document': document, 'quality': quality,
                                           'source_lang': 'en', 'target_lang': 'ar', **extra})

    def test_pasting_text_is_no_longer_possible(self):
        r = self.client.post(self.url, {'input_type': 'paste', 'paste_text': 'hello ' * 20,
                                        'source_lang': 'en', 'target_lang': 'ar'}).json()
        self.assertFalse(r['ok'])
        self.assertEqual(Translation.objects.count(), 0)

    @override_settings(ANTHROPIC_API_KEY='')
    def test_claude_tiers_are_refused_without_a_key(self):
        for quality in ('formatted', 'premium'):
            self.assertFalse(self._post(pdf_upload(1), quality).json()['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_premium_needs_a_pdf_and_a_limited_page_count(self):
        self.assertFalse(self._post(docx_upload('hello world'), 'premium').json()['ok'])
        self.assertFalse(self._post(pdf_upload(11), 'premium').json()['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_every_option_is_charged_its_quote_by_the_page(self):
        from apps.credits import docai_bridge
        body = self._post(pdf_upload(3), 'premium').json()
        self.assertTrue(body['ok'], body)
        job = Translation.objects.get(pk=body['pk'])
        self.assertEqual((job.quality, job.page_count, job.service_key), ('premium', 3, 'translate_premium'))
        self.assertEqual(100000 - balance(self.user), job.credits_used)
        three = docai_bridge.quote('translate_premium', docai_bridge.size_of_pdf(pdf_upload(3).read()), 'ar')['points']
        one = docai_bridge.quote('translate_premium', docai_bridge.size_of_pdf(pdf_upload(1).read()), 'ar')['points']
        self.assertEqual(job.credits_used, three)
        self.assertGreater(three, 2 * one)                            # three pages cost about three times one
        before = balance(self.user)
        self.assertTrue(self._post(docx_upload('hello world ' * 20), 'formatted').json()['ok'])
        self.assertGreater(before - balance(self.user), 0)

    def test_prices_come_from_enjaz_docai_and_rank_by_tier(self):
        from apps.credits import docai_bridge
        for key in ('translate', 'translate_pdf', 'translate_premium'):
            self.assertIsNone(pricing.floor_points(key))              # priced by the document, not by worst-case caps
            self.assertEqual(get_service_cost(key), docai_bridge.page_price_points(key))
        self.assertLess(get_service_cost('translate'), get_service_cost('translate_pdf'))
        self.assertLess(get_service_cost('translate_pdf'), get_service_cost('translate_premium'))

    def test_premium_job_builds_a_pdf_and_it_can_be_downloaded(self):
        pk = self._post(pdf_upload(2), 'premium').json()['pk']
        with mock.patch('apps.translator.services.claude.chat', FakeClaude()) as fake:
            from .tasks import run_translation
            Translation.objects.filter(pk=pk).update(status='processing')
            run_translation(pk)
        job = Translation.objects.get(pk=pk)
        self.assertEqual(job.status, 'complete', job.error_message)
        self.assertEqual(len(fake.calls), 5)                                    # glossary + (build + review) per page
        self.assertEqual([c['service_key'] for c in fake.calls], ['translate_premium'] * 5)   # the glossary is part of the job
        self.assertEqual([len(c['images']) for c in fake.calls if c.get('images')], [1, 2, 1, 2])   # review sees original + render
        self.assertTrue(all(c['effort'] == 'high' for c in fake.calls if c.get('images')))       # the pages: Opus at high effort
        r = self.client.get(reverse('translator:download', args=[pk, 'pdf']))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        import fitz
        self.assertEqual(len(fitz.open(stream=r.content, filetype='pdf')), 2)
        self.assertIn('مرحبا', job.translated_text)

    def test_premium_failure_on_any_page_refunds(self):
        pk = self._post(pdf_upload(2), 'premium').json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        bad = {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': 'busy', 'code': 'http_429'}
        with mock.patch('apps.translator.services.claude.chat', return_value=bad):
            from .tasks import run_translation
            run_translation(pk)
        self.assertEqual(Translation.objects.get(pk=pk).status, 'failed')
        self.assertEqual(balance(self.user), 100000)

    def test_formatted_job_uses_the_pdf_service(self):
        pk = self._post(docx_upload('hello world ' * 20), 'formatted').json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        fake = FakeClaude(html='مرحبا بالعالم')
        with mock.patch('apps.translator.services.claude.chat', fake):
            from .tasks import run_translation
            run_translation(pk)
        job = Translation.objects.get(pk=pk)
        self.assertEqual((job.status, job.translated_text), ('complete', 'مرحبا بالعالم'))
        self.assertEqual(fake.calls[0]['service_key'], 'translate_pdf')

    def test_model_html_is_made_safe_before_rendering(self):
        from . import services
        evil = ('<style>@import url(http://evil.test/x.css);body{background:url(http://evil.test/a.png)}p{color:red}</style>'
                '<script>alert(1)</script><p onclick="x()" style="background:url(http://evil.test/b.png)">Hi'
                '<img src="http://evil.test/i.png"></p><a href="http://evil.test">l</a>')
        parts, text = services._clean_html('```html\n' + evil + '\n```', 210, 297, 'ar')
        doc = services._page_document(parts, 210, 297)
        for bad in ('evil.test', '<script', 'onclick', '@import'):
            self.assertNotIn(bad, doc)
        self.assertIn('color:red', doc)
        self.assertIn('Hi', text)
        with self.assertRaises(ValueError):
            services._offline_fetcher('http://evil.test/a.png')
        with self.assertRaises(ValueError):
            services._offline_fetcher('file:///etc/passwd')

    def test_layout_that_can_overlap_is_removed_from_model_css(self):
        from . import services
        html = ('<style>body{width:210mm;height:297mm;overflow:hidden;position:relative}'
                '.h{position:absolute;top:10mm;left:5mm;height:12mm;transform:rotate(3deg);float:left;margin-top:-4mm;color:#123456}'
                '.s{max-height:20mm;width:794px}</style>'
                '<div class="h" style="position:fixed;height:30px;color:blue">Title</div><p class="s">x</p>')
        parts, _ = services._clean_html(html, 210, 297, 'en')
        css = parts['css'].replace(' ', '')
        for bad in ('position', 'top:', 'left:', 'transform', 'float', 'overflow', 'max-height', '-4mm', 'height:297mm'):
            self.assertNotIn(bad, css)
        self.assertIn('color:#123456', css)
        self.assertIn('min-height:12mm', css)          # decorative blocks keep a minimum size, text still flows
        self.assertIn('width:100%', css)               # page-wide widths follow the page (210mm and 794px both)
        self.assertIn('color:blue', parts['html'])
        self.assertNotIn('position', parts['html'])

    def test_text_running_off_the_side_is_rejected(self):
        from . import services
        wide, _ = services._clean_html('<div style="width:1000px;white-space:nowrap">' + 'wide ' * 40 + '</div>', 210, 297, 'en')
        wide['css'] = '.w{white-space:nowrap}'
        wide['html'] = '<p class="w" style="margin:0">' + 'wide ' * 60 + '</p>'
        self.assertTrue(services._text_outside(wide, 210, 297, 1.0))
        fits, _ = services._clean_html('<p>fits</p>', 210, 297, 'en')
        self.assertFalse(services._text_outside(fits, 210, 297, 1.0))
        # a full-width block with page margins (the real-world failure) now stays inside the page
        parts, _ = services._clean_html('<style>body{padding:15mm;width:210mm}</style><div style="width:210mm;padding:10mm">'
                                        + 'text ' * 300 + '</div>', 210, 297, 'en')
        self.assertTrue(services._page_pdf(parts, 210, 297))

    def test_every_page_is_exactly_one_page_with_all_its_text(self):
        import fitz
        from . import services
        long_html = '<style>p{font-size:12pt;margin:0 0 3mm}</style>' + ''.join(
            f'<p>Paragraph {i} ' + 'lorem ipsum dolor sit amet ' * 6 + '</p>' for i in range(28))
        parts, text = services._clean_html(long_html, 210, 297, 'en')
        self.assertGreater(len(fitz.open(stream=__import__('weasyprint').HTML(
            string=services._page_document(parts, 210, 297)).write_pdf(), filetype='pdf')), 1)   # overflows at full size…
        pdf = services._page_pdf(parts, 210, 297)                                                  # …but is fitted, not clipped
        doc = fitz.open(stream=pdf, filetype='pdf')
        self.assertEqual(len(doc), 1)
        self.assertAlmostEqual(doc[0].rect.width, 595, delta=2)
        for i in (0, 14, 27):
            self.assertIn(f'Paragraph {i}', doc[0].get_text())
        absurd = '<p>' + 'word ' * 20000 + '</p>'
        with self.assertRaises(ValueError):
            services._page_pdf(services._clean_html(absurd, 210, 297, 'en')[0], 210, 297)

    def test_pages_share_one_glossary_for_names(self):
        from . import services
        pages = [{'jpeg': b'x', 'text': 'شركة بنان للتقنية', 'w_mm': 210, 'h_mm': 297},
                 {'jpeg': b'x', 'text': 'بنان تقدم الخدمة', 'w_mm': 210, 'h_mm': 297}]
        replies = iter([{'ok': True, 'content': 'بنان | Banan\nnot a line', 'error': None}])
        with mock.patch('apps.translator.services.claude.chat', side_effect=lambda *a, **k: next(replies)):
            self.assertEqual(services._glossary(pages, 'ar', 'en').strip(), 'بنان | Banan')
        self.assertEqual(services._glossary(pages[:1], 'ar', 'en'), '')       # one page: nothing to keep consistent
        self.assertIn('بنان | Banan', services._premium_system('ar', 'en', 210, 297, '  بنان | Banan'))

    def test_a_page_that_cannot_fit_is_retried_once_then_fails_and_refunds(self):
        pk = self._post(pdf_upload(1), 'premium').json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        fake = FakeClaude(html='<p>' + 'word ' * 20000 + '</p>')
        with mock.patch('apps.translator.services.claude.chat', fake):
            from .tasks import run_translation
            run_translation(pk)
        self.assertEqual(len(fake.calls), 2)                                    # first try + one retry
        self.assertEqual(Translation.objects.get(pk=pk).status, 'failed')
        self.assertEqual(balance(self.user), 100000)


@override_settings(ANTHROPIC_API_KEY='k')
class ClaudeClientTests(TestCase):
    def setUp(self):
        self.user = make_user('cl', balance=1000)

    def _resp(self, text='ok', stop='end_turn'):
        return mock.Mock(content=[mock.Mock(type='text', text=text)], stop_reason=stop,
                         usage=mock.Mock(input_tokens=1000, output_tokens=2000,
                                         cache_creation_input_tokens=0, cache_read_input_tokens=0))

    def test_call_is_priced_capped_and_recorded(self):
        from apps.credits import claude
        from apps.credits.usage import usage_context
        with usage_context(self.user, 'translate_pdf', 1), \
             mock.patch('apps.credits.claude._complete', return_value=self._resp()) as create:
            res = claude.chat('sys', 'hello')
        self.assertTrue(res['ok'])
        kw = create.call_args.args[1]
        self.assertEqual((kw['model'], kw['max_tokens']), ('claude-opus-5-5', limits.LIMITS['translate_pdf'].out_tokens))
        row = AIUsage.objects.get(user=self.user, service_key='translate_pdf')
        self.assertEqual(row.model, 'claude-opus-5-5')                     # every document service: the best model
        self.assertAlmostEqual(float(row.cost_usd), (1000 * 4.00 + 2000 * 20.00) / 1e6, places=6)

    def test_extra_calls_truncation_and_foreign_services_are_refused(self):
        from apps.credits import claude
        from apps.credits.usage import usage_context
        with usage_context(self.user, 'translate_pdf', 1), \
             mock.patch('apps.credits.claude._complete', return_value=self._resp(stop='max_tokens')):
            self.assertEqual(claude.chat('s', 'u')['code'], 'max_tokens')
            self.assertEqual(claude.chat('s', 'u')['code'], 'calls')        # one unit = one call
        self.assertEqual(claude.chat('s', 'u', service_key='headline')['code'], 'unpriced')   # a DeepSeek service


@override_settings(ANTHROPIC_API_KEY='k', TRANSLATE_PREMIUM_WORKERS=1, RQ_REDIS_URL='')
class PremiumReviewAndPreviewTests(TestCase):
    PAGE = {'jpeg': b'\xff\xd8x', 'text': 'hello', 'w_mm': 210, 'h_mm': 297, 'index': 0}

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        self.user = make_user('rev', balance=100000)
        self.client.force_login(self.user)

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _replies(self, *contents):
        it = iter(contents)
        calls = []

        def chat(system, user, **kw):
            calls.append((system, user, kw))
            return {'ok': True, 'content': next(it), 'tokens': 1, 'finish': 'end_turn', 'error': None}
        return chat, calls

    def test_reviewer_ok_keeps_the_first_build_and_a_correction_replaces_it(self):
        from . import services
        first = '<p style="color:#111">first</p>'
        chat, calls = self._replies(first, 'OK')
        with mock.patch('apps.translator.services.claude.chat', chat):
            r = services._translate_page(self.PAGE, 'en', 'ar')
        self.assertTrue(r['ok'])
        self.assertIn('first', r['text'])
        self.assertIn('Current HTML', calls[1][1])
        self.assertIn('first', calls[1][1])
        chat, _ = self._replies(first, '<p>corrected</p>')
        with mock.patch('apps.translator.services.claude.chat', chat):
            self.assertIn('corrected', services._translate_page(self.PAGE, 'en', 'ar')['text'])

    def test_removed_layout_tricks_are_reported_to_the_reviewer_which_must_rebuild(self):
        from . import services
        absolute = '<style>.logo{position:absolute;right:0;top:0}</style><div class="logo">L</div><p>text</p>'
        parts, _ = services._clean_html(absolute, 210, 297, 'en')
        self.assertEqual(parts['dropped'], ['position:absolute'])
        chat, calls = self._replies(absolute, '<div style="display:flex;justify-content:space-between"><span>text</span><b>L</b></div>')
        with mock.patch('apps.translator.services.claude.chat', chat):
            r = services._translate_page(self.PAGE, 'en', 'ar')
        self.assertIn('position:absolute', calls[1][1])
        self.assertIn('flexbox or grid', calls[1][1])
        self.assertIn('text', r['text'])
        self.assertEqual(services._clean_html('<p style="margin:-3mm">x</p>', 210, 297, 'en')[0]['dropped'], ['margin'])

    def test_unfittable_first_build_is_repaired_by_the_reviewer(self):
        from . import services
        chat, calls = self._replies('<p>' + 'word ' * 20000 + '</p>', '<p>short and fine</p>')
        with mock.patch('apps.translator.services.claude.chat', chat):
            r = services._translate_page(self.PAGE, 'en', 'ar')
        self.assertTrue(r['ok'])
        self.assertEqual(len(calls[1][2]['images']), 1)               # no render to show: the original only
        self.assertIn('could NOT be laid out', calls[1][1])

    def test_a_bad_correction_never_replaces_a_good_build(self):
        from . import services
        chat, _ = self._replies('<p>good</p>', '<p>' + 'word ' * 20000 + '</p>')
        with mock.patch('apps.translator.services.claude.chat', chat):
            self.assertIn('good', services._translate_page(self.PAGE, 'en', 'ar')['text'])

    def test_logo_is_cut_from_the_original_pdf_and_stamps_or_big_regions_are_not(self):
        import fitz
        from . import services
        src = fitz.open()
        page = src.new_page(width=595, height=842)
        page.draw_rect(fitz.Rect(500, 40, 560, 100), color=None, fill=(0.9, 0.6, 0.1))     # the "logo"
        data = src.tobytes()
        crop = services._crop_from_pdf(data, 0)
        html = ('<p>Title</p><img data-crop="0.84,0.04,0.95,0.12" style="width:20mm">'
                '<img data-crop="0,0,1,1"><img data-crop="nonsense"><img src="http://evil.test/x.png">')
        parts, _ = services._clean_html(html, 210, 297, 'en', crop)
        self.assertEqual(parts['html'].count('<img'), 1)
        self.assertIn('src="data:image/png;base64,', parts['html'])
        self.assertNotIn('data-crop', parts['html'])
        self.assertNotIn('evil.test', parts['html'])
        self.assertTrue(services._page_pdf(parts, 210, 297))             # the data: image survives rendering
        self.assertEqual(services._clean_html('<img data-crop="0.1,0.1,0.2,0.2">', 210, 297, 'en', None)[0]['html'], '')

    def test_a_rough_logo_box_snaps_to_the_exact_graphic(self):
        import base64
        import fitz
        from PIL import Image
        from . import services
        src = fitz.open()
        page = src.new_page(width=595, height=842)
        page.draw_rect(fitz.Rect(500, 40, 560, 100), color=None, fill=(0.9, 0.6, 0.1))        # vector logo
        page.draw_line((40, 130), (555, 130), color=(0.9, 0.6, 0.1), width=3)                  # header rule right below it
        buf = io.BytesIO()
        Image.new('RGB', (40, 40), (200, 30, 30)).save(buf, 'PNG')
        page.insert_image(fitz.Rect(40, 40, 100, 100), stream=buf.getvalue())                  # raster logo on the other side
        data = src.tobytes()
        snap = lambda box: services._snap_to_graphic(fitz.open(stream=data, filetype='pdf')[0], fitz.Rect(*box))
        vec = snap((480, 20, 590, 125))                  # loose box around the vector logo, touching the rule's neighbourhood
        self.assertAlmostEqual(vec.x0, 498.5, delta=1); self.assertAlmostEqual(vec.y1, 101.5, delta=1)
        img = snap((20, 20, 130, 120))
        self.assertAlmostEqual(img.x0, 38.5, delta=1); self.assertAlmostEqual(img.x1, 101.5, delta=1)
        self.assertEqual(tuple(snap((200, 300, 300, 400))), (200, 300, 300, 400))              # nothing there: keep the box
        uri = services._crop_from_pdf(data, 0)(480 / 595, 20 / 842, 590 / 595, 125 / 842)
        png = Image.open(io.BytesIO(base64.b64decode(uri.split(',', 1)[1])))
        self.assertLess(png.width / png.height, 1.1)                                           # square logo, no stray rule in the crop

    def test_page_structure_becomes_markup_for_the_word_file(self):
        from apps.core import textdoc
        from . import services
        html = ('<div><div style="display:flex"><span>2026-10-27</span><span>Logo</span></div><h1>Client Plan</h1><h2>Goals</h2>'
                '<ul><li>One</li><li>Two</li></ul><ol><li>First</li><li>Second</li></ol>'
                '<table><tr><th>Item</th><th>Price</th></tr><tr><td>A</td><td>5</td></tr></table><p>Closing <b>words</b>.</p></div>')
        _, text = services._clean_html(html, 210, 297, 'en')
        self.assertEqual(text, '2026-10-27 Logo\n\n# Client Plan\n\n## Goals\n\n- One\n- Two\n\n1. First\n2. Second\n\n'
                               '| Item | Price |\n| A | 5 |\n\nClosing words.')
        kinds = {b['kind'] for b in textdoc.parse(text)}
        self.assertEqual(kinds, {'para', 'heading', 'item', 'table'})        # headings, lists and a table are recognised

    def test_premium_result_offers_a_word_download_with_real_structure(self):
        import zipfile
        pk = self.client.post(reverse('translator:translate'), {
            'document': pdf_upload(1), 'quality': 'premium', 'source_lang': 'en', 'target_lang': 'ar'}).json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        fake = FakeClaude(html='<h1>عنوان</h1><ul><li>بند أول</li></ul><p>نص</p>')
        with mock.patch('apps.translator.services.claude.chat', fake):
            from .tasks import run_translation
            run_translation(pk)
        page = self.client.get(reverse('translator:result', args=[pk])).content.decode()
        self.assertIn(reverse('translator:download', args=[pk, 'docx']), page)
        r = self.client.get(reverse('translator:download', args=[pk, 'docx']))
        self.assertIn('wordprocessingml', r['Content-Type'])
        xml = zipfile.ZipFile(io.BytesIO(r.content)).read('word/document.xml').decode()
        self.assertIn('عنوان', xml)
        self.assertIn('بند أول', xml)

    def test_formatted_result_is_a_stored_pdf_shown_embedded(self):
        pk = self.client.post(reverse('translator:translate'), {
            'document': docx_upload('hello world ' * 20), 'quality': 'formatted',
            'source_lang': 'en', 'target_lang': 'ar'}).json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        with mock.patch('apps.translator.services.claude.chat', FakeClaude(html='# عنوان\n\nمرحبا بالعالم')):
            from .tasks import run_translation
            run_translation(pk)
        job = Translation.objects.get(pk=pk)
        self.assertTrue(job.output_pdf)
        page = self.client.get(reverse('translator:result', args=[pk])).content.decode()
        self.assertIn(reverse('translator:preview', args=[pk]), page)          # embedded preview
        self.assertNotIn('data-pane="original"', page)                         # not the text view
        r = self.client.get(reverse('translator:preview', args=[pk]))
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/pdf'))
        self.assertIn('inline', r['Content-Disposition'])
        self.assertEqual(r['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(self.client.get(reverse('translator:download', args=[pk, 'pdf']))['Content-Type'], 'application/pdf')
        self.client.force_login(make_user('stranger'))
        self.assertEqual(self.client.get(reverse('translator:preview', args=[pk])).status_code, 404)

    def test_standard_result_stays_a_text_view(self):
        pk = self.client.post(reverse('translator:translate'), {
            'document': docx_upload('hello world ' * 20), 'quality': 'standard',
            'source_lang': 'en', 'target_lang': 'ar'}).json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        with mock.patch('apps.translator.services.translate_document', return_value=OK):
            from .tasks import run_translation
            run_translation(pk)
        page = self.client.get(reverse('translator:result', args=[pk])).content.decode()
        self.assertIn('data-pane="original"', page)
        self.assertNotIn(reverse('translator:preview', args=[pk]), page)

    def test_premium_jobs_get_a_longer_stale_window(self):
        self.assertEqual(Translation(quality='premium').stale_minutes, 45)
        self.assertIsNone(Translation(quality='standard').stale_minutes)


class DesignWordTests(TestCase):
    """The premium Word copy is written from the stored page design, not from the PDF."""

    LOGO = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')

    def page(self, rtl=False):
        css = (".page{padding:10mm 12mm;font-family:'Cairo';color:#1c1733;font-size:11pt}"
               ".top{display:flex;justify-content:space-between;align-items:center;border-bottom:3px solid #f0a820;padding-bottom:6mm}"
               ".date{color:#777777;font-size:9pt}.logo{width:18mm}"
               "h1{font-size:26pt;margin:8mm 0 4mm}h2{font-size:14pt;border-bottom:1px solid #dddddd;padding-bottom:2mm;margin-top:7mm}"
               ".band{background-color:#1e3a8a;color:#ffffff;padding:4mm;margin:4mm 0}"
               "table{width:100%;border-collapse:collapse}th{background-color:#f3f1f8;font-weight:700}td,th{border:1px solid #cccccc;padding:2mm}"
               "p{margin:0 0 3mm;text-align:justify;line-height:1.6}")
        html = ('<div class="page"><div class="top"><span class="date">2026-10-27</span><img class="logo" src="%s"></div>'
                '<h1>Client Plan</h1><h2>Summary</h2><p>The vendor prepares a persuasive file.</p>'
                '<div class="band"><b>Total:</b> 1,200 USD</div>'
                '<h2>Goals</h2><ul><li>First goal</li><li>Second goal</li></ul><ol><li>Step one</li><li>Step two</li></ol>'
                '<table><tr><th>Item</th><th>Price</th></tr><tr><td>A</td><td>5</td></tr></table></div>') % self.LOGO
        if rtl:
            html = html.replace('Client Plan', 'خطة العميل').replace('The vendor prepares a persuasive file.', 'يجهّز البائع ملفًا مقنعًا.')
        return {'css': css, 'html': html, 'dir': 'rtl' if rtl else 'ltr', 'lang': 'ar' if rtl else 'en',
                'w_mm': 210, 'h_mm': 297, 'note': 'Machine translation'}

    def _open(self, data):
        from docx import Document
        return Document(io.BytesIO(data))

    def test_word_copy_carries_text_logo_tables_and_the_page_size(self):
        from . import design_docx
        doc = self._open(design_docx.build([self.page()]))
        text = '\n'.join(p.text for p in doc.paragraphs) + '\n' + '\n'.join(
            c.text for tb in doc.tables for row in tb.rows for c in row.cells)
        for expected in ('Client Plan', 'Summary', 'vendor prepares', 'Total:', 'First goal', 'Step two', 'Item', 'Price', '2026-10-27'):
            self.assertIn(expected, text)
        self.assertGreaterEqual(len(doc.tables), 3)                     # header row, filled band, data table
        self.assertEqual(doc.element.xml.count('<wp:inline'), 1)        # the logo, inside the header row
        self.assertAlmostEqual(doc.sections[0].page_width.mm, 210, delta=0.5)
        xml = doc.element.xml
        self.assertIn('F0A820', xml.upper())                            # the gold rule under the header
        self.assertIn('1E3A8A', xml.upper())                            # the band's fill
        self.assertIn('F3F1F8', xml.upper())                            # table header fill
        self.assertIn('w:sz w:val="52"', xml)                           # 26pt heading

    def test_arabic_page_is_right_to_left_with_text_in_logical_order(self):
        from . import design_docx
        doc = self._open(design_docx.build([self.page(rtl=True)]))
        xml = doc.element.xml
        self.assertIn('خطة العميل', xml)
        self.assertIn('يجهّز البائع ملفًا مقنعًا.', xml)                # logical order, not the scrambled PDF text
        self.assertIn('<w:bidi', xml)
        self.assertIn('w:bidiVisual', xml)                              # the flex row mirrors
        self.assertIn('<w:rtl', xml)

    def test_word_xml_follows_the_schema_order_that_word_insists_on(self):
        from apps.core.docx_utils import _ORDER
        from . import design_docx
        for rtl in (False, True):
            doc = self._open(design_docx.build([self.page(rtl), self.page(rtl)]))
            self.assertEqual(len(doc.sections), 2)
            for parent in doc.element.iter():
                name = parent.tag.rsplit('}', 1)[-1]
                if name in _ORDER:
                    children = [c.tag.rsplit('}', 1)[-1] for c in parent]
                    ranks = [_ORDER[name].index(c) for c in children if c in _ORDER[name]]
                    self.assertEqual(ranks, sorted(ranks), (name, children))
                    self.assertEqual(len(children), len(set(children)), (name, children))

    def test_premium_job_stores_the_design_and_the_download_uses_it(self):
        import zipfile
        pk = self.client_job()
        r = self.client.get(reverse('translator:download', args=[pk, 'docx']))
        xml = zipfile.ZipFile(io.BytesIO(r.content)).read('word/document.xml').decode()
        self.assertIn('F0A820', xml.upper())                            # design colours: not the plain-text fallback
        footers = ''.join(zipfile.ZipFile(io.BytesIO(r.content)).read(n).decode()
                          for n in zipfile.ZipFile(io.BytesIO(r.content)).namelist() if n.startswith('word/footer'))
        self.assertIn('ترجمة آلية', footers)                            # the not-certified note is on the page footer

    def client_job(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        cm = override_settings(MEDIA_ROOT=media, ANTHROPIC_API_KEY='k', TRANSLATE_PREMIUM_WORKERS=1, RQ_REDIS_URL='')
        cm.enable()
        self.addCleanup(cm.disable)
        self.client.force_login(make_user('dw', balance=100000))
        pk = self.client.post(reverse('translator:translate'), {
            'document': pdf_upload(1), 'quality': 'premium', 'source_lang': 'en', 'target_lang': 'ar'}).json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        page = self.page(rtl=True)
        fake = FakeClaude(html='<style>%s</style>%s' % (page['css'], page['html']))
        with mock.patch('apps.translator.services.claude.chat', fake):
            from .tasks import run_translation
            run_translation(pk)
        self.assertEqual(Translation.objects.get(pk=pk).status, 'complete')
        self.assertTrue(Translation.objects.get(pk=pk).design)
        return pk
