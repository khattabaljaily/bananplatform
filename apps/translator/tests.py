from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.credits.models import UserCredits
from apps.credits.tests import make_user
from apps.credits.utils import get_service_cost

from .models import Translation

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
        self.price = get_service_cost('translate')

    def _start(self):
        r = self.client.post(reverse('translator:translate'),
                             {'input_type': 'paste', 'paste_text': 'hello world ' * 20, 'source_lang': 'en', 'target_lang': 'ar'})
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
        self.assertEqual(balance(self.user), 1000 - self.price)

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
        self.assertEqual(balance(self.user), 1000 - self.price)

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
                             {'input_type': 'paste', 'paste_text': 'hello world ' * 20, 'source_lang': 'en', 'target_lang': 'ar'})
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
