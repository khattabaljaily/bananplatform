"""DOCAI_MODE='api': the document services are run by enjaz-docai-api; the wallet, the refund and the stored result stay
here. The API itself is faked: the conversation with it is tested in DocaiApiClientTests."""
import base64
from unittest import mock

import requests
from django.test import TestCase, override_settings
from django.urls import reverse
from enjaz_docai import pricing, source

from apps.translator.models import Translation

from . import docai_api, docai_bridge
from .charging import job_run
from .models import AIUsage
from .tests import docx_upload, make_user
from .tests_docai import balance, text_pdf

API = {'URL': 'http://docai.test', 'KEY': 'edk_test'}
_NO_NETWORK = mock.patch('apps.credits.docai_bridge.count_tokens', side_effect=pricing.estimate_tokens)
_CONFIRM = mock.patch('apps.credits.docai_bridge.confirmed', return_value=True)


def setUpModule():
    _NO_NETWORK.start()
    _CONFIRM.start()


def tearDownModule():
    _NO_NETWORK.stop()
    _CONFIRM.stop()


def job(text='', status='done', price='0.05', design=None, error=None, files=None):
    out = {'id': 'j1', 'status': status, 'price_usd': price, 'dense_pages': '1', 'text': text, 'design': design,
           'files': [{'name': n, 'bytes': len(b)} for n, b in (files or {}).items()],
           'usage': {'input_tokens': 1000, 'output_tokens': 500}}
    if error:
        out['error'] = error
    return out, dict(files or {})


@override_settings(DOCAI_MODE='api', DOCAI_API=API)
class ServicesThroughTheApiTests(TestCase):
    def setUp(self):
        self.user = make_user('api', balance=100000)

    def run_in(self, service_key, call, reply, paid=0):
        """Run `call()` the way the worker does (under the job's charge), with the API answering `reply`."""
        with mock.patch('apps.credits.docai_api.run', return_value=reply) as api, \
                mock.patch('apps.credits.claude.chat') as claude:
            with job_run(self.user, service_key, paid=paid) as charge:
                result = call()
                charge.success()
        claude.assert_not_called()                                     # this app makes no Claude call of its own
        return result, api

    def test_translation_of_text_sends_the_text_and_languages(self):
        from apps.translator import services
        result, api = self.run_in('translate', lambda: services.translate_document(source.from_text('Hello'), 'en', 'ar'),
                                  job('مرحبا'))
        self.assertEqual(result, {'ok': True, 'content': 'مرحبا', 'error': None})
        args, kwargs = api.call_args
        self.assertEqual((args[0], args[2], args[3]), ('translate_document', None, 'Hello'))
        self.assertEqual((kwargs['source_language'], kwargs['target_language']), ('en', 'ar'))

    def test_translation_of_a_pdf_sends_the_pdf_itself(self):
        from apps.translator import services
        pdf = text_pdf(1)
        _result, api = self.run_in('translate_pdf', lambda: services.translate_formatted(source.from_pdf(pdf), 'en', 'ar'),
                                   job('# عقد'))
        args = api.call_args.args
        self.assertEqual((args[0], args[1], args[3]), ('translate_formatted', 'document.pdf', None))
        import fitz
        self.assertEqual(fitz.open(stream=args[2], filetype='pdf').page_count, 1)

    def test_designed_translation_returns_the_pdf_text_and_design(self):
        from apps.translator import services
        design = [{'css': '', 'html': '<p>x</p>', 'dir': 'rtl', 'lang': 'ar', 'w_mm': 210, 'h_mm': 297, 'note': ''}]
        result, api = self.run_in('translate_premium', lambda: services.translate_premium(text_pdf(1), 'en', 'ar'),
                                  job('نص', design=design, files={'result.pdf': b'%PDF-x'}))
        self.assertEqual((result['ok'], result['pdf'], result['text'], result['design']), (True, b'%PDF-x', 'نص', design))
        self.assertEqual(api.call_args.args[0], 'translate_premium')
        self.assertTrue(api.call_args.kwargs['disclaimer'])

    def test_summaries_pick_their_option(self):
        from apps.summarizer import services
        src = source.from_text('A long agreement.')
        for call, key, option in (
                (lambda: services.summarize_document(src, 'short', 'en'), 'summarize', 'summarize_document'),
                (lambda: services.summarize_with_claude(src, 'short', 'en', premium=False), 'summarize_pdf', 'summarize_formatted'),
                (lambda: services.summarize_with_claude(src, 'short', 'en', premium=True), 'summarize_premium', 'summarize_premium')):
            result, api = self.run_in(key, call, job('ملخص'))
            self.assertEqual((result['ok'], result['content'], api.call_args.args[0]), (True, 'ملخص', option))
            self.assertEqual(api.call_args.kwargs['length'], 'short')

    def test_word_standard_and_designed(self):
        from apps.pdf_cleaner import services
        result, api = self.run_in('pdf_to_word_cleaner', lambda: services.clean_pdf_to_docx(text_pdf(1)),
                                  job(files={'result.docx': b'PK-word'}))
        self.assertEqual((result['ok'], result['docx_bytes'], api.call_args.args[0]), (True, b'PK-word', 'pdf_to_word'))
        result, api = self.run_in('pdf_cleaner_premium', lambda: services.premium_pdf_to_docx(text_pdf(1)),
                                  job(design=[], files={'result.docx': b'PK-word', 'preview.pdf': b'%PDF-p'}))
        self.assertEqual((result['docx_bytes'], result['pdf_bytes']), (b'PK-word', b'%PDF-p'))
        self.assertEqual(api.call_args.args[0], 'pdf_to_word_premium')

    def test_ocr(self):
        from apps.ocr_tools import services
        result, api = self.run_in('ocr_extract', lambda: services.extract_text_from_document('scan.png', b'\x89PNG'), job('نص الصفحة'))
        self.assertEqual(result, {'ok': True, 'text': 'نص الصفحة'})
        self.assertEqual((api.call_args.args[0], api.call_args.args[1]), ('ocr_text', 'scan.png'))

    def test_the_tokens_are_recorded_like_a_call_made_here(self):
        from apps.ocr_tools import services
        self.run_in('ocr_extract', lambda: services.extract_text_from_document('a.png', b'x'), job('t'))
        usage = AIUsage.objects.get()
        self.assertEqual((usage.service_key, usage.model, usage.prompt_tokens, usage.completion_tokens, usage.success),
                         ('ocr_extract', 'claude-opus-5-5', 1000, 500, True))

    def test_an_unreachable_api_fails_without_leaking_details(self):
        from apps.ocr_tools import services
        with mock.patch('apps.credits.docai_api.run', side_effect=docai_api.ApiError('secret detail', 'network')):
            result = services.extract_text_from_document('a.png', b'x')
        self.assertFalse(result['ok'])
        self.assertNotIn('secret detail', result['error'])

    def test_a_failed_job_fails_and_no_text_says_so(self):
        from apps.ocr_tools import services
        for code, expect in (('truncated', 'had a problem'), ('no_text', 'cannot read')):
            reply = job(status='failed', error={'code': code, 'message': 'cannot read'})
            with mock.patch('apps.credits.docai_api.run', return_value=reply):
                result = services.extract_text_from_document('a.png', b'x')
            self.assertFalse(result['ok'])
            self.assertIn(expect, result['error'])

    def test_charging_clearly_less_than_the_apis_price_is_reported_but_not_more(self):
        from apps.ocr_tools import services
        with self.assertLogs('apps.credits.docai_bridge', 'WARNING') as logs:
            self.run_in('ocr_extract', lambda: services.extract_text_from_document('a.png', b'x'), job('t', price='9.99'), paid=100)
        self.assertIn('prices the run at 9990 points', logs.output[0])
        with self.assertNoLogs('apps.credits.docai_bridge', 'WARNING'):
            self.run_in('ocr_extract', lambda: services.extract_text_from_document('a.png', b'x'), job('t', price='0.05'), paid=100)
            self.run_in('ocr_extract', lambda: services.extract_text_from_document('a.png', b'x'), job('t', price='9.99'), paid=0)

    @override_settings(DOCAI_MODE='library')
    def test_in_library_mode_the_api_is_never_called(self):
        from apps.ocr_tools import services
        with mock.patch('apps.credits.docai_api.run') as api, \
                mock.patch('apps.credits.docai_bridge.chat', return_value={'ok': True, 'content': 'x'}):
            services.extract_text_from_document('a.png', b'x')
        api.assert_not_called()


@override_settings(DOCAI_MODE='api', DOCAI_API=API, ANTHROPIC_API_KEY='k', RQ_REDIS_URL='')
class TranslatorThroughTheApiTests(TestCase):
    """The whole path of a job: price, charge, the worker, the API, the stored result, the refund."""

    def setUp(self):
        self.user = make_user('flow', balance=100000)
        self.client.force_login(self.user)

    def start(self):
        pk = self.client.post(reverse('translator:translate'), {'document': docx_upload('hello world ' * 20),
                                                                'source_lang': 'en', 'target_lang': 'ar'}).json()['pk']
        Translation.objects.filter(pk=pk).update(status='processing')
        return pk

    def test_a_finished_job_is_stored(self):
        from apps.translator.tasks import run_translation
        pk = self.start()
        with mock.patch('apps.credits.docai_api.run', return_value=job('مرحبا بالعالم', price='0.01')):
            run_translation(pk)
        self.assertEqual(Translation.objects.get(pk=pk).translated_text, 'مرحبا بالعالم')
        self.assertEqual(Translation.objects.get(pk=pk).status, 'complete')
        self.assertLess(balance(self.user), 100000)

    def test_a_failed_job_is_refunded(self):
        from apps.translator.tasks import run_translation
        pk = self.start()
        with mock.patch('apps.credits.docai_api.run', return_value=job(status='failed', error={'code': 'refusal', 'message': 'x'})):
            run_translation(pk)
        self.assertEqual(Translation.objects.get(pk=pk).status, 'failed')
        self.assertEqual(balance(self.user), 100000)

    def test_an_unreachable_api_is_refunded(self):
        from apps.translator.tasks import run_translation
        pk = self.start()
        with mock.patch('apps.credits.docai_api.run', side_effect=docai_api.ApiError('down', 'network')):
            run_translation(pk)
        self.assertEqual((Translation.objects.get(pk=pk).status, balance(self.user)), ('failed', 100000))


class DocaiApiClientTests(TestCase):
    def response(self, status=200, body=None, content=b''):
        r = mock.Mock(status_code=status, content=content)
        r.json.return_value = body
        return r

    @override_settings(DOCAI_API=API, DOCAI_POLL_SECONDS=0)
    def test_a_job_from_start_to_wipe_takes_every_file(self):
        files = [{'name': 'result.docx', 'bytes': 3}, {'name': 'preview.pdf', 'bytes': 3}]
        replies = [self.response(202, {'id': 'j', 'status': 'queued'}),
                   self.response(200, {'id': 'j', 'status': 'done', 'files': files}),
                   self.response(200, content=b'DOC'), self.response(200, content=b'PDF'), self.response(200, {'deleted': True})]
        with mock.patch('apps.credits.docai_api.requests.request', side_effect=replies) as call:
            done, got = docai_api.run('pdf_to_word_premium', 'a.pdf', b'%PDF', target_language='')
        self.assertEqual((done['status'], got), ('done', {'result.docx': b'DOC', 'preview.pdf': b'PDF'}))
        self.assertEqual([c.args[0] for c in call.call_args_list], ['POST', 'GET', 'GET', 'GET', 'DELETE'])
        first = call.call_args_list[0]
        self.assertEqual(first.kwargs['headers'], {'Authorization': 'Bearer edk_test'})
        self.assertEqual(first.kwargs['data'], {'option': 'pdf_to_word_premium'})

    @override_settings(DOCAI_API=API)
    def test_text_goes_as_json(self):
        with mock.patch('apps.credits.docai_api.requests.request', return_value=self.response(202, {'id': 'j'})) as call:
            docai_api.submit('translate_document', 'text.txt', None, 'Hello', target_language='ar')
        self.assertEqual(call.call_args.kwargs['json'], {'option': 'translate_document', 'target_language': 'ar', 'text': 'Hello'})

    @override_settings(DOCAI_API=API, DOCAI_POLL_SECONDS=0, DOCAI_JOB_TIMEOUT_SECONDS=-1)
    def test_a_job_that_never_ends_times_out_and_is_still_wiped(self):
        replies = [self.response(202, {'id': 'j', 'status': 'queued'}), self.response(200, {'deleted': True})]
        with mock.patch('apps.credits.docai_api.requests.request', side_effect=replies) as call:
            with self.assertRaises(docai_api.ApiError) as raised:
                docai_api.run('ocr_text', 'a.pdf', b'%PDF')
        self.assertEqual((raised.exception.code, call.call_args_list[-1].args[0]), ('timeout', 'DELETE'))

    @override_settings(DOCAI_API=API)
    def test_errors_of_the_api_and_of_the_network(self):
        refused = self.response(402, {'error': {'code': 'budget_exceeded', 'message': 'used up'}})
        with mock.patch('apps.credits.docai_api.requests.request', return_value=refused):
            with self.assertRaises(docai_api.ApiError) as raised:
                docai_api.submit('ocr_text', 'a.pdf', b'x')
        self.assertEqual(raised.exception.code, 'budget_exceeded')
        with mock.patch('apps.credits.docai_api.requests.request', side_effect=requests.ConnectionError('down')):
            with self.assertRaises(docai_api.ApiError) as raised:
                docai_api.submit('ocr_text', 'a.pdf', b'x')
        self.assertEqual(raised.exception.code, 'network')

    @override_settings(DOCAI_API={})
    def test_missing_configuration_is_an_error_not_a_crash(self):
        with self.assertRaises(docai_api.ApiError) as raised:
            docai_api.submit('ocr_text', 'a.pdf', b'x')
        self.assertEqual(raised.exception.code, 'config')
