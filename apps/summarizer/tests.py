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

from .models import Summary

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

TEXT = 'The vendor prepares a persuasive file for the client. ' * 12
MARKDOWN_AR = '## الخلاصة\n\nيجهّز البائع ملفًا مقنعًا.\n\n## النقاط الرئيسية\n\n- **أول** نقطة\n- ثاني نقطة\n\n| البند | السعر |\n|---|---|\n| أ | 5 |\n'


def balance(user):
    return UserCredits.objects.get(user=user).balance


def claude_reply(content=MARKDOWN_AR):
    calls = []

    def chat(system, user, **kw):
        calls.append((system, user, kw))
        return {'ok': True, 'content': content, 'tokens': 1, 'finish': 'end_turn', 'error': None}
    chat.calls = calls
    return chat


@override_settings(ANTHROPIC_API_KEY='k', DEEPSEEK_API_KEY='k', RQ_REDIS_URL='')
class SummaryTierTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        self.user = make_user('sm', balance=100000)
        self.client.force_login(self.user)

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _start(self, quality, lang='ar'):
        r = self.client.post(reverse('summarizer:summarize'), {
            'input_type': 'paste', 'paste_text': TEXT, 'length': 'medium', 'output_lang': lang, 'quality': quality}).json()
        self.assertTrue(r['ok'], r)
        Summary.objects.filter(pk=r['pk']).update(status='processing')
        return r['pk']

    def _run(self, pk, chat):
        from .tasks import run_summary
        with mock.patch('apps.summarizer.services.claude.chat', chat):
            run_summary(pk)
        return Summary.objects.get(pk=pk)

    def test_tiers_are_priced_by_rank_and_charged_their_quote(self):
        from apps.credits import docai_bridge
        self.assertLess(get_service_cost('summarize'), get_service_cost('summarize_pdf'))      # the price of a dense page
        self.assertLess(get_service_cost('summarize_pdf'), get_service_cost('summarize_premium'))
        charged = []
        for quality, key in (('standard', 'summarize'), ('formatted', 'summarize_pdf'), ('premium', 'summarize_premium')):
            before = balance(self.user)
            pk = self._start(quality)
            quote = docai_bridge.quote(key, docai_bridge.size_of_text(TEXT))['points']
            self.assertEqual(before - balance(self.user), quote, quality)
            self.assertEqual(Summary.objects.get(pk=pk).service_key, key)
            charged.append(quote)
        self.assertEqual(charged, sorted(set(charged)))           # the same text: two options never cost the same

    @override_settings(ANTHROPIC_API_KEY='')
    def test_claude_tiers_are_refused_without_a_key(self):
        for quality in ('formatted', 'premium'):
            r = self.client.post(reverse('summarizer:summarize'), {'input_type': 'paste', 'paste_text': TEXT, 'quality': quality}).json()
            self.assertFalse(r['ok'])
        self.assertEqual(balance(self.user), 100000)

    def test_formatted_summary_is_a_stored_pdf_shown_embedded(self):
        pk = self._start('formatted')
        chat = claude_reply()
        job = self._run(pk, chat)
        self.assertEqual(job.status, 'complete', job.error_message)
        self.assertEqual(chat.calls[0][2]['service_key'], 'summarize_pdf')
        self.assertEqual(chat.calls[0][2]['effort'], 'medium')   # as MyDocHub runs it
        self.assertTrue(job.output_pdf)
        page = self.client.get(reverse('summarizer:result', args=[pk])).content.decode()
        self.assertIn(reverse('summarizer:preview', args=[pk]), page)
        self.assertNotIn('id="summaryRendered"', page)                     # not the text view
        r = self.client.get(reverse('summarizer:preview', args=[pk]))
        self.assertEqual((r.status_code, r['Content-Type'], r['X-Frame-Options']), (200, 'application/pdf', 'SAMEORIGIN'))
        self.assertTrue(r.content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('summarizer:pdf', args=[pk]))['Content-Type'], 'application/pdf')
        self.client.force_login(make_user('stranger'))
        self.assertEqual(self.client.get(reverse('summarizer:preview', args=[pk])).status_code, 404)

    def test_premium_summary_uses_opus_at_high_effort_and_a_designed_pdf_with_matching_word(self):
        import fitz
        pk = self._start('premium')
        chat = claude_reply()
        job = self._run(pk, chat)
        self.assertEqual(job.status, 'complete', job.error_message)
        self.assertEqual((chat.calls[0][2]['service_key'], chat.calls[0][2]['effort']), ('summarize_premium', 'high'))
        self.assertIn('exactly as in the document', chat.calls[0][0])
        self.assertTrue(job.design)
        pdf = self.client.get(reverse('summarizer:preview', args=[pk])).content
        doc = fitz.open(stream=pdf, filetype='pdf')
        self.assertGreaterEqual(len(doc), 1)
        word = self.client.get(reverse('summarizer:download', args=[pk, 'docx']))
        xml = zipfile.ZipFile(io.BytesIO(word.content)).read('word/document.xml').decode()
        self.assertIn('4C2A9A', xml.upper())                               # the design's band colour: not the plain fallback
        self.assertIn('يجهّز البائع ملفًا مقنعًا.', xml)                   # logical Arabic text
        self.assertIn('<w:bidi', xml)

    def test_formatted_word_is_structured_not_raw_markdown(self):
        pk = self._start('formatted')
        self._run(pk, claude_reply())
        word = self.client.get(reverse('summarizer:download', args=[pk, 'docx']))
        xml = zipfile.ZipFile(io.BytesIO(word.content)).read('word/document.xml').decode()
        self.assertIn('الخلاصة', xml)
        self.assertNotIn('##', xml)
        self.assertNotIn('**', xml)
        self.assertIn('<w:tbl>', xml)                                      # the table survived

    def test_failed_claude_call_refunds(self):
        pk = self._start('premium')
        bad = lambda *a, **k: {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': 'busy', 'code': 'http_429'}
        job = self._run(pk, bad)
        self.assertEqual(job.status, 'failed')
        self.assertEqual(balance(self.user), 100000)

    def test_standard_summary_is_unchanged(self):
        pk = self._start('standard')
        from .tasks import run_summary
        with mock.patch('apps.summarizer.services.summarize_document', return_value={'ok': True, 'content': '## A\n\n- b'}):
            run_summary(pk)
        job = Summary.objects.get(pk=pk)
        self.assertEqual((job.status, job.summary_text, bool(job.output_pdf)), ('complete', '## A\n\n- b', False))
        page = self.client.get(reverse('summarizer:result', args=[pk])).content.decode()
        self.assertIn('id="summaryRendered"', page)
        self.assertNotIn(reverse('summarizer:preview', args=[pk]), page)

    def test_markdown_becomes_textdoc_markup(self):
        from . import services
        out = services.summary_markup(MARKDOWN_AR)
        self.assertIn('## الخلاصة', out)
        self.assertIn('- أول نقطة', out)
        self.assertNotIn('---', out)
        self.assertIn('| البند | السعر |', out)
