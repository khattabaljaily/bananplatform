import uuid
from decimal import Decimal
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.credits.models import AIUsage, ServiceCost, UserCredits

from .intake import voice
from .intake.merge import merge_documents
from .models import SourceDocument

User = get_user_model()
PW = 'StrongPass123!456'

STT = dict(
    STT_PROVIDER='groq', STT_API_KEY='k',
    STT_PROVIDERS={'groq': {'url': 'https://stt.example/v1/audio/transcriptions', 'model': 'whisper-large-v3'}},
    STT_PRICING_USD_PER_MIN={'whisper-large-v3': 0.06},
)
SPEECH = 'اسمي ليلى حسن وأعمل مديرة تسويق في شركة الخليج للتجزئة منذ عام ألفين وواحد وعشرين'
VOICE_DATA = {'personal': {'full_name': 'ليلى حسن'}, 'experiences': [
    {'company': 'شركة الخليج للتجزئة', 'position': 'مديرة تسويق', 'start_date': '2021', 'is_current': True}]}


def stt_ok(text=SPEECH, duration=30.0):
    r = mock.Mock(status_code=200)
    r.raise_for_status.return_value = None
    r.json.return_value = {'text': text, 'duration': duration}
    return r


class VoiceModuleTests(TestCase):
    @override_settings(STT_PROVIDER='', STT_API_KEY='')
    def test_disabled_without_configuration(self):
        self.assertFalse(voice.is_enabled())
        self.assertFalse(voice.transcribe(b'x', 'a.webm')['ok'])

    @override_settings(STT_PROVIDER='groq', STT_API_KEY='')
    def test_disabled_without_key(self):
        self.assertFalse(voice.is_enabled())

    def test_validate_upload(self):
        self.assertIsNone(voice.validate_upload('voice.webm', 1000))
        self.assertIsNotNone(voice.validate_upload('voice.exe', 1000))
        self.assertIsNotNone(voice.validate_upload('voice.webm', 0))
        self.assertIsNotNone(voice.validate_upload('voice.webm', voice.MAX_BYTES + 1))

    @override_settings(**STT)
    def test_request_shape_and_cost(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok(duration=90)) as post:
            res = voice.transcribe(b'audio', 'voice.webm', 'ar')
        self.assertTrue(res['ok'])
        args, kw = post.call_args
        self.assertEqual(args[0], 'https://stt.example/v1/audio/transcriptions')
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer k'})
        self.assertEqual((kw['data']['model'], kw['data']['language'], kw['data']['response_format']),
                         ('whisper-large-v3', 'ar', 'verbose_json'))
        row = AIUsage.objects.get()
        self.assertEqual((row.audio_seconds, row.cost_usd, row.success), (90, Decimal('0.090000'), True))

    @override_settings(**STT)
    def test_auto_language_when_no_hint(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok()) as post:
            voice.transcribe(b'a', 'v.webm', '')
        self.assertNotIn('language', post.call_args.kwargs['data'])

    @override_settings(**STT)
    def test_failures_are_recorded_and_reported(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', side_effect=requests.Timeout):
            self.assertFalse(voice.transcribe(b'a', 'v.webm')['ok'])
        with mock.patch('apps.cv_builder.intake.voice.requests.post', side_effect=requests.ConnectionError('x')):
            self.assertFalse(voice.transcribe(b'a', 'v.webm')['ok'])
        self.assertEqual(AIUsage.objects.filter(success=False).count(), 2)

    @override_settings(**STT)
    def test_over_long_audio_is_rejected(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok(duration=voice.MAX_SECONDS + 5)):
            self.assertFalse(voice.transcribe(b'a', 'v.webm')['ok'])


@override_settings(**STT)
class VoiceViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='vv', email='vv@example.com', password=PW)
        ServiceCost.objects.update_or_create(service_key='intake_voice', defaults={'service_name': 'Voice', 'base_cost': 25})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 100
        credits.save()
        self.client.force_login(self.user)
        self.batch = uuid.uuid4()
        self.url = reverse('cv_builder:intake_voice')

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def _post(self, name='voice.webm', content=b'\x1aE\xdf\xa3' + b'0' * 100, **extra):
        data = {'batch': str(self.batch), 'consent': '1', 'audio': SimpleUploadedFile(name, content, content_type='audio/webm'), **extra}
        return self.client.post(self.url, data)

    def _llm(self, data=VOICE_DATA):
        return {'ok': True, 'doc_type': 'cv', 'data': data, 'content': '', 'tokens': 9, 'error': None}

    def test_happy_path_creates_voice_document_charges_and_stores_no_audio(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok()), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=self._llm()) as ex:
            body = self._post().json()
        self.assertTrue(body['ok'], body)
        self.assertEqual(body['doc']['type'], 'voice')
        self.assertIn('ليلى', body['doc']['transcript'])
        self.assertEqual(ex.call_args.kwargs.get('source'), 'voice')
        doc = SourceDocument.objects.get()
        self.assertEqual((doc.doc_type, doc.batch), ('voice', self.batch))
        self.assertFalse(doc.file)                      # audio is never stored
        self.assertEqual(doc.extracted_text, SPEECH)
        self.assertEqual(self._balance(), 75)
        row = AIUsage.objects.filter(service_key='intake_voice').order_by('id').first()
        self.assertEqual((row.audio_seconds, row.points_charged), (30, 25))

    def test_requires_consent_and_valid_input_without_charge(self):
        self.assertEqual(self.client.post(self.url, {'batch': str(self.batch),
                         'audio': SimpleUploadedFile('v.webm', b'x' * 10)}).status_code, 400)
        self.assertEqual(self._post(name='v.exe').status_code, 400)
        self.assertEqual(self.client.post(self.url, {'batch': str(self.batch), 'consent': '1'}).status_code, 400)
        self.assertEqual(self._balance(), 100)

    def test_stt_failure_refunds(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', side_effect=requests.ConnectionError('x')):
            self.assertFalse(self._post().json()['ok'])
        self.assertEqual(self._balance(), 100)
        self.assertEqual(SourceDocument.objects.count(), 0)

    def test_too_little_speech_refunds(self):
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok(text='hmm', duration=2)), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document') as ex:
            body = self._post().json()
        self.assertFalse(body['ok'])
        ex.assert_not_called()
        self.assertEqual(self._balance(), 100)

    def test_llm_failure_refunds(self):
        bad = {'ok': False, 'doc_type': 'other', 'data': {}, 'content': '', 'tokens': 0, 'error': 'boom'}
        with mock.patch('apps.cv_builder.intake.voice.requests.post', return_value=stt_ok()), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=bad):
            self.assertFalse(self._post().json()['ok'])
        self.assertEqual(self._balance(), 100)

    @override_settings(STT_PROVIDER='', STT_API_KEY='')
    def test_disabled_provider_refuses_and_refunds(self):
        r = self._post()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(self._balance(), 100)

    def test_start_page_shows_mic_only_when_enabled(self):
        self.assertIn('id="vrStart"', self.client.get(reverse('cv_builder:start')).content.decode())
        with override_settings(STT_PROVIDER='', STT_API_KEY=''):
            self.assertNotIn('id="vrStart"', self.client.get(reverse('cv_builder:start')).content.decode())

    def test_voice_document_merges_with_other_documents(self):
        cv = {'experiences': [{'company': 'شركة الخليج للتجزئة', 'position': 'مديرة تسويق', 'start_date': '2021-03',
                               'description': 'قادت فريقاً'}]}
        merged = merge_documents([
            {'id': 1, 'doc_type': 'voice', 'data': VOICE_DATA}, {'id': 2, 'doc_type': 'cv', 'data': cv}])
        self.assertEqual(len(merged['experiences']), 1)
        exp = merged['experiences'][0]
        self.assertEqual(exp['start_date'], '2021-03')           # precise CV date beats the spoken year
        self.assertEqual(exp['_sources'], [1, 2])

    def test_voice_can_provide_the_title_and_name(self):
        merged = merge_documents([{'id': 1, 'doc_type': 'voice', 'data': dict(VOICE_DATA, title='سيرة ليلى')}])
        self.assertEqual(merged['title'], 'سيرة ليلى')
        self.assertEqual(merged['personal']['full_name'], 'ليلى حسن')
