"""Background AI jobs (apps/core/background.py, apps/contracts/tasks.py) for every tool, the same checks each."""

from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.credits.models import UserCredits
from apps.credits import docai_bridge
from apps.credits.tests import make_user
from apps.credits.utils import get_service_cost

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

OK_TEXT = {'ok': True, 'content': 'done', 'error': None}
BAD = {'ok': False, 'content': '', 'error': 'boom'}


def balance(user):
    return UserCredits.objects.get(user=user).balance


def _png():
    import base64
    return SimpleUploadedFile('scan.png', base64.b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='),
        content_type='image/png')


# name, start url, start data (callable), do url, service key, model path, task path, patched service, ok result
TOOLS = [
    ('summarizer', 'summarizer:summarize', lambda: {'input_type': 'paste', 'paste_text': 'word ' * 60, 'length': 'short', 'output_lang': 'en'},
     'summarizer:do_summarize', 'summarize', 'apps.summarizer.models.Summary', 'apps.summarizer.tasks.run_summary',
     'apps.summarizer.services.summarize_document', OK_TEXT),
    ('cv_analyzer', 'cv_analyzer:analyze', lambda: {'pasted_text': 'Experienced engineer ' * 10, 'job_title': 'Dev'},
     'cv_analyzer:do_analyze', 'cv_analyze', 'apps.cv_analyzer.models.CvAnalysis', 'apps.cv_analyzer.tasks.run_analysis',
     'apps.cv_analyzer.services.analyze_cv', OK_TEXT),
    ('ocr', 'ocr_tools:extract', lambda: {'document': _png(), 'language_hint': 'auto'},
     'ocr_tools:do_extract', 'ocr_extract', 'apps.ocr_tools.models.OCRJob', 'apps.ocr_tools.tasks.run_ocr',
     'apps.ocr_tools.services.extract_text_from_document', {'ok': True, 'text': 'scanned text'}),
]


def _import(path):
    import importlib
    module, name = path.rsplit('.', 1)
    return getattr(importlib.import_module(module), name)


@override_settings(DEEPSEEK_API_KEY='k', RQ_REDIS_URL='redis://example.invalid:6379/0')
class BackgroundToolTests(TestCase):
    def setUp(self):
        import tempfile
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        self.user = make_user('bg', balance=100000)
        self.client.force_login(self.user)

    def tearDown(self):
        import shutil
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _start(self, tool):
        name, url, data, do_name, *_ = tool
        r = self.client.post(reverse(url), data())
        self.assertTrue(r.json()['ok'], (name, r.content[:200]))
        pk = r.json()['pk']
        with mock.patch('apps.core.jobs.queue') as queue:
            body = self.client.post(reverse(do_name, args=[pk])).json()
        queue.return_value.enqueue.assert_called_once()
        return pk, body

    def _status(self, tool, pk):
        ns = tool[3].split(':')[0]
        return self.client.get(reverse(f'{ns}:status', args=[pk])).json()

    def _work(self, tool, pk, result):
        with mock.patch(tool[7], return_value=result):
            _import(tool[6])(pk)

    def test_queued_then_finished_by_the_worker(self):
        for tool in TOOLS:
            with self.subTest(tool[0]):
                before = balance(self.user)
                pk, body = self._start(tool)
                self.assertEqual((body['ok'], body['done'], body['status']), (True, False, 'processing'))
                self.assertFalse(self._status(tool, pk)['done'])
                self._work(tool, pk, tool[8])
                self.assertEqual(self._status(tool, pk)['status'], 'complete')
                if tool[4] in docai_bridge.SERVICES:                  # a document: priced by its pages, as quoted
                    self.assertGreater(before - balance(self.user), 0)
                else:
                    self.assertEqual(balance(self.user), before - get_service_cost(tool[4]))
                page = self.client.get(self._status(tool, pk)['result_url'])
                self.assertEqual(page.status_code, 200)

    def test_failure_is_refunded_and_reported(self):
        for tool in TOOLS:
            with self.subTest(tool[0]):
                before = balance(self.user)
                pk, _ = self._start(tool)
                self._work(tool, pk, BAD)
                status = self._status(tool, pk)
                self.assertEqual((status['ok'], status['done'], status['error']), (False, True, 'boom'))
                self.assertEqual(balance(self.user), before)

    def test_never_started_or_run_twice(self):
        for tool in TOOLS:
            with self.subTest(tool[0]):
                pk, _ = self._start(tool)
                self.assertEqual(self.client.post(reverse(tool[3], args=[pk])).status_code, 404)
                self._work(tool, pk, tool[8])
                self._work(tool, pk, BAD)                        # a duplicate delivery changes nothing
                self.assertEqual(self._status(tool, pk)['status'], 'complete')

    def test_lost_job_is_failed_and_refunded_once(self):
        for tool in TOOLS:
            with self.subTest(tool[0]):
                before = balance(self.user)
                pk, _ = self._start(tool)
                _import(tool[5]).objects.filter(pk=pk).update(started_at=timezone.now() - timedelta(minutes=25))
                self.assertEqual(self._status(tool, pk)['status'], 'failed')
                self.assertEqual(self._status(tool, pk)['status'], 'failed')
                self.assertEqual(balance(self.user), before)
                self._work(tool, pk, tool[8])                    # a late worker cannot overwrite it
                self.assertEqual(self._status(tool, pk)['status'], 'failed')

    def test_status_is_only_for_the_owner(self):
        for tool in TOOLS:
            with self.subTest(tool[0]):
                pk, _ = self._start(tool)
                self.client.force_login(make_user(f'other_{tool[0]}'))
                ns = tool[3].split(':')[0]
                self.assertEqual(self.client.get(reverse(f'{ns}:status', args=[pk])).status_code, 404)
                self.client.force_login(self.user)


@override_settings(DEEPSEEK_API_KEY='k', RQ_REDIS_URL='redis://example.invalid:6379/0')
class BackgroundContractTests(TestCase):
    def setUp(self):
        from apps.contracts.models import Contract
        self.user = make_user('ct', balance=100000)
        self.client.force_login(self.user)
        self.contract = Contract.objects.create(user=self.user, title='Car', contract_type='car_sale', language='en',
                                                party_a_name='A', party_b_name='B', contract_date=timezone.now().date())
        self.price = get_service_cost('generate_contract')

    def _generate(self):
        with mock.patch('apps.core.jobs.queue') as queue:
            body = self.client.post(reverse('contracts:generate', args=[self.contract.pk])).json()
        return body, queue

    def _status(self):
        return self.client.get(reverse('contracts:generation_status', args=[self.contract.pk])).json()

    def _work(self, result):
        from apps.contracts.tasks import run_contract_generation
        with mock.patch('apps.contracts.services.generate_contract', return_value=result):
            run_contract_generation(self.contract.pk)

    def test_generated_in_the_background_and_charged_once(self):
        body, queue = self._generate()
        self.assertEqual((body['ok'], body['done']), (True, False))
        again, queue2 = self._generate()                         # a second click follows the same run
        queue2.return_value.enqueue.assert_not_called()
        self.assertEqual(balance(self.user), 100000 - self.price)
        self._work({'ok': True, 'content': 'Article 1: Sale', 'error': None})
        self.assertEqual((self._status()['ok'], self._status()['done']), (True, True))
        self.contract.refresh_from_db()
        self.assertEqual((self.contract.status, self.contract.generated_content), ('complete', 'Article 1: Sale'))
        self.assertEqual(self.client.get(reverse('contracts:dashboard')).status_code, 200)

    def test_failure_is_refunded_and_can_be_retried(self):
        self._generate()
        self._work(BAD)
        status = self._status()
        self.assertEqual((status['ok'], status['error']), (False, 'boom'))
        self.assertEqual(balance(self.user), 100000)
        body, queue = self._generate()                           # trying again starts a new run
        queue.return_value.enqueue.assert_called_once()
        self.assertEqual(balance(self.user), 100000 - self.price)

    def test_lost_generation_is_refunded_once(self):
        from apps.contracts.models import Contract
        self._generate()
        Contract.objects.filter(pk=self.contract.pk).update(gen_started_at=timezone.now() - timedelta(minutes=25))
        self.assertFalse(self._status()['ok'])
        self.assertFalse(self._status()['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_preview_waits_while_generating(self):
        self._generate()
        page = self.client.get(reverse('contracts:preview', args=[self.contract.pk])).content.decode()
        self.assertIn(reverse('contracts:generation_status', args=[self.contract.pk]), page)
