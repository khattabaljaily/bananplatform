import base64
import io
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
import uuid

import anthropic
import fitz
import httpx2
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.credits.models import AIUsage, ServiceCost, UserCredits

from .intake import extract, vision
from .intake.passport import looks_like_passport
from .models import SourceDocument

User = get_user_model()
PW = 'StrongPass123!456'
KEY = dict(ANTHROPIC_API_KEY='sk-test', VISION_MODEL='claude-haiku-5-5')
KEY_EXAGGERATED_PRICES = dict(KEY, AI_PRICING_USD_PER_M={'claude-haiku-5-5': {'input': 1.0, 'cache_hit': 0.1, 'output': 2.0}})
MRZ = ("P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10")
CERT = {'educations': [{'institution': 'جامعة الخرطوم', 'degree': 'بكالوريوس', 'end_date': '2018-07'}]}


def jpeg(size=(800, 600), color=(240, 240, 240)):
    buf = io.BytesIO(); Image.new('RGB', size, color).save(buf, 'JPEG'); return buf.getvalue()


def scanned_pdf(pages=1):
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.draw_rect(fitz.Rect(50, 50, 300, 200), fill=(0.8, 0.8, 0.8))   # shapes only: no text layer
    return doc.tobytes()


def model_reply(text, stop='end_turn', inp=3000, out=900):
    return SimpleNamespace(
        content=[SimpleNamespace(type='thinking', text=''), SimpleNamespace(type='text', text=text)],
        stop_reason=stop, usage=SimpleNamespace(input_tokens=inp, output_tokens=out,
                                                cache_creation_input_tokens=0, cache_read_input_tokens=0))


def api_error(cls, status):
    req = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
    return cls(message='x', response=httpx2.Response(status, request=req), body=None)


class PrepareImagesTests(TestCase):
    def test_large_image_is_downscaled_and_oriented(self):
        img = Image.new('RGB', (4000, 3000), (200, 200, 200))
        exif = img.getexif(); exif[274] = 6                    # rotate 90°: the phone held the camera sideways
        buf = io.BytesIO(); img.save(buf, 'JPEG', exif=exif)
        out = vision.prepare_images('photo.jpg', buf.getvalue())
        self.assertEqual(len(out), 1)
        w, h = Image.open(io.BytesIO(out[0])).size
        self.assertEqual(max(w, h), vision.MAX_EDGE)
        self.assertGreater(h, w)                               # now upright (portrait)

    def test_png_with_alpha_becomes_rgb_jpeg(self):
        buf = io.BytesIO(); Image.new('RGBA', (300, 300), (10, 20, 30, 128)).save(buf, 'PNG')
        out = vision.prepare_images('x.png', buf.getvalue())
        self.assertEqual(Image.open(io.BytesIO(out[0])).format, 'JPEG')

    def test_scanned_pdf_pages_are_capped(self):
        self.assertEqual(len(vision.prepare_images('s.pdf', scanned_pdf(7))), vision.MAX_PAGES)

    def test_garbage_raises_value_error(self):
        with self.assertRaises(ValueError):
            vision.prepare_images('x.jpg', b'not an image')
        with self.assertRaises(ValueError):
            vision.prepare_images('x.pdf', b'not a pdf')


class ExtractHelpersTests(TestCase):
    def test_kinds(self):
        self.assertEqual([extract.kind_of(n) for n in ('a.JPG', 'b.png', 'c.pdf', 'd.docx', 'e.exe')],
                         ['image', 'image', 'pdf', 'docx', 'other'])

    def test_text_layer_detection(self):
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Hello text layer ' * 10)
        self.assertGreaterEqual(len(extract.pdf_text_layer(doc.tobytes())), extract.MIN_TEXT_LAYER_CHARS)
        self.assertLess(len(extract.pdf_text_layer(scanned_pdf())), extract.MIN_TEXT_LAYER_CHARS)

    def test_garbled_mrz_pair_in_a_photo_still_looks_like_a_passport(self):
        garbled = "x\nPCUTOERIKSSONCCANNAKMARIAKKKKKKKKKKKKKKKKKKK\nL898902C36UTO7408122F1204159ZE184226BKKKKK10\ny"
        self.assertTrue(looks_like_passport(garbled, from_image=True))
        self.assertFalse(looks_like_passport(garbled))                      # in a text file the filler '<' is required

    def test_resume_text_is_never_taken_for_a_passport(self):
        """Regression: an uppercase skills line starting with 'P' made a user's own CV look like a passport."""
        cv = (
            "KHATTAB ALJAILY\nProfessional programmer, 7 years of experience\nSKILLS\n"
            "PYTHON DJANGO REST API SQLSERVER MYSQL HTML CSS JAVASCRIPT FRAMEWORK\n"
            "PROFESSIONALPROGRAMMER7YEARSOFEXPERIENCEINWEBSYSTEMS\n"
            "PROGRAMMINGFOREVERYBODYGETTINGSTARTEDWITHPYTHON2024\n"
            "UI & GRAPHICS DESIGN | SYSTEM ANALYSIS | DATABASE MANAGING AND DESIGN\n"
            "+97466623126  khattabaljaily@gmail.com\nCreated on enjazplatform.com"
        )
        for from_image in (False, True):
            self.assertFalse(looks_like_passport(cv, from_image=from_image), from_image)

    def test_even_two_uppercase_lines_with_digits_need_the_mrz_filler_in_text_files(self):
        two = "PYTHONDJANGOSQLSERVERMYSQLHTMLCSSJAVASCRIPT\n20262025202420232022202120202019201820172016"
        self.assertFalse(looks_like_passport(two))

    def test_real_mrz_is_still_detected_in_text_and_images(self):
        self.assertTrue(looks_like_passport(MRZ))
        self.assertTrue(looks_like_passport(MRZ, from_image=True))
        self.assertTrue(looks_like_passport("PASSPORT\n" + MRZ.replace('\n', '\n ')))


@override_settings(**KEY_EXAGGERATED_PRICES)
class ReadDocumentTests(TestCase):
    def _run(self, reply=None, error=None):
        client = mock.Mock()
        if error:
            client.messages.create.side_effect = error
        else:
            client.messages.create.return_value = reply
        with mock.patch('anthropic.Anthropic', return_value=client) as ctor:
            res = vision.read_document([jpeg(), jpeg()], 'cert.jpg')
        return res, client, ctor

    def test_request_shape_result_and_cost(self):
        res, client, ctor = self._run(model_reply(json.dumps({'doc_type': 'academic', **CERT})))
        self.assertTrue(res['ok'])
        self.assertEqual((res['doc_type'], res['data']), ('academic', CERT))
        kw = client.messages.create.call_args.kwargs
        self.assertEqual(kw['model'], 'claude-haiku-5-5')
        self.assertEqual(kw['output_config'], {'effort': 'low'})
        self.assertNotIn('temperature', kw)                    # sampling params are rejected on this model family
        blocks = kw['messages'][0]['content']
        self.assertEqual([b['type'] for b in blocks], ['image', 'image', 'text'])
        self.assertEqual(blocks[0]['source']['media_type'], 'image/jpeg')
        self.assertTrue(base64.b64decode(blocks[0]['source']['data']).startswith(b'\xff\xd8'))
        self.assertIn('passport', kw['system'].lower())        # privacy instruction present
        self.assertIn('Never invent', kw['system'])
        self.assertEqual(ctor.call_args.kwargs['api_key'], 'sk-test')
        row = AIUsage.objects.get()
        self.assertEqual((row.prompt_tokens, row.completion_tokens, row.success), (3000, 900, True))
        self.assertEqual(row.cost_usd, Decimal('0.004800'))     # 3000*1 + 900*2 per million

    def test_model_flags_identity_document(self):
        res, *_ = self._run(model_reply('{"doc_type": "passport"}'))
        self.assertEqual((res['ok'], res['doc_type'], res['data']), (True, 'passport', {}))

    def test_json_wrapped_in_text_is_parsed(self):
        res, *_ = self._run(model_reply('Here you go:\n```json\n' + json.dumps({'doc_type': 'cv', 'skills': []}) + '\n```'))
        self.assertTrue(res['ok'])

    def test_errors_become_friendly_messages_and_failed_usage(self):
        cases = [
            (api_error(anthropic.AuthenticationError, 401), 'not available'),
            (api_error(anthropic.RateLimitError, 429), 'busy'),
            (api_error(anthropic.BadRequestError, 400), 'could not be processed'),
            (api_error(anthropic.InternalServerError, 500), 'problem'),
            (anthropic.APIConnectionError(request=httpx2.Request('POST', 'https://x')), 'Could not reach'),
        ]
        for err, fragment in cases:
            res, *_ = self._run(error=err)
            self.assertFalse(res['ok'])
            self.assertIn(fragment, res['error'], type(err).__name__)
            self.assertNotIn('sk-test', res['error'])
        self.assertEqual(AIUsage.objects.filter(success=False).count(), len(cases))

    def test_refusal_truncation_and_bad_json(self):
        for reply, fragment in ((model_reply('', stop='refusal'), 'could not read'),
                                (model_reply('{"doc_type":', stop='max_tokens'), 'too long'),
                                (model_reply('sorry, cannot'), 'understand')):
            res, *_ = self._run(reply)
            self.assertFalse(res['ok'])
            self.assertIn(fragment, res['error'])

    @override_settings(ANTHROPIC_API_KEY='')
    def test_disabled_without_key(self):
        self.assertFalse(vision.is_enabled())


class VisionUploadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='vu', email='vu@example.com', password=PW)
        for key, cost in (('intake_doc', 10), ('intake_vision', 15)):
            ServiceCost.objects.update_or_create(service_key=key, defaults={'service_name': key, 'base_cost': cost})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 100
        credits.save()
        self.client.force_login(self.user)
        self.batch = uuid.uuid4()
        self.url = reverse('cv_builder:intake_upload')

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def _post(self, name, content, ctype='image/jpeg'):
        return self.client.post(self.url, {'batch': str(self.batch), 'consent': '1',
                                           'file': SimpleUploadedFile(name, content, content_type=ctype)})

    def _vision_ok(self, doc_type='academic', data=CERT):
        return {'ok': True, 'doc_type': doc_type, 'data': data, 'error': None}

    @override_settings(**KEY)
    def test_photo_is_read_by_vision_charged_as_vision_and_original_kept(self):
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value='some text'), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document', return_value=self._vision_ok()) as rd, \
             mock.patch('apps.cv_builder.views.intake.services.extract_document') as text_llm:
            body = self._post('degree.jpg', jpeg()).json()
        self.assertTrue(body['ok'], body)
        self.assertEqual(body['doc']['type'], 'academic')
        rd.assert_called_once()
        text_llm.assert_not_called()                         # DeepSeek is not used for pictures
        self.assertEqual(self._balance(), 85)                # 15 points
        doc = SourceDocument.objects.get()
        self.assertTrue(doc.file)
        self.assertEqual(doc.extracted_text, '')
        self.assertEqual(doc.extracted_data, CERT)
        doc.purge_file()

    @override_settings(**KEY)
    def test_scanned_pdf_is_charged_text_price_then_topped_up(self):
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=''), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document', return_value=self._vision_ok()):
            body = self._post('scan.pdf', scanned_pdf(), 'application/pdf').json()
        self.assertTrue(body['ok'], body)
        self.assertEqual(self._balance(), 85)                # 10 up front + 5 top-up = 15 total, not 25
        SourceDocument.objects.get().purge_file()

    @override_settings(**KEY)
    def test_scanned_pdf_with_too_little_balance_is_refused_and_refunded(self):
        UserCredits.objects.filter(user=self.user).update(balance=12)
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=''), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document') as rd:
            r = self._post('scan.pdf', scanned_pdf(), 'application/pdf')
        self.assertEqual(r.status_code, 402)
        rd.assert_not_called()
        self.assertEqual(self._balance(), 12)

    @override_settings(**KEY)
    def test_vision_failure_refunds_everything_and_records_the_failure(self):
        bad = {'ok': False, 'doc_type': 'other', 'data': {}, 'error': 'The AI service is busy. Please try again in a minute.'}
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value='x'), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document', return_value=bad):
            body = self._post('degree.jpg', jpeg()).json()
        self.assertFalse(body['ok'])
        self.assertEqual(self._balance(), 100)
        failed = SourceDocument.objects.get()
        self.assertEqual(failed.status, 'failed')
        self.assertFalse(failed.file)
        self.assertEqual(failed.extracted_text, '')

    @override_settings(**KEY)
    def test_passport_photo_never_reaches_the_model(self):
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=MRZ), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document') as rd, \
             mock.patch('anthropic.Anthropic') as sdk:
            body = self._post('passport.jpg', jpeg()).json()
        rd.assert_not_called()
        sdk.assert_not_called()
        self.assertTrue(body['ok'])
        self.assertTrue(body['free'])
        self.assertEqual(body['doc']['identity'], 'Anna Maria Eriksson')
        self.assertEqual(self._balance(), 100)
        doc = SourceDocument.objects.get()
        self.assertFalse(doc.file)
        self.assertEqual(doc.extracted_text, '')

    @override_settings(**KEY)
    def test_passport_recognised_by_the_model_is_handled_locally_and_free(self):
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value='blurry'), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document', return_value=self._vision_ok('passport', {})):
            body = self._post('id.jpg', jpeg()).json()
        self.assertFalse(body['ok'])                         # MRZ unreadable locally → asks for a clearer photo
        self.assertEqual(self._balance(), 100)
        self.assertFalse(SourceDocument.objects.filter(status='extracted').exists())

    @override_settings(ANTHROPIC_API_KEY='')
    def test_without_a_key_poor_ocr_is_refused_not_charged(self):
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=''), \
             mock.patch('apps.cv_builder.views.intake.extract.ocr_with_confidence', return_value=('garbage', 31.0, 40)), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document') as llm:
            body = self._post('degree.jpg', jpeg()).json()
        self.assertFalse(body['ok'])
        self.assertIn('AI reading', body['error'])
        llm.assert_not_called()                              # no points spent sending junk to the LLM
        self.assertEqual(self._balance(), 100)
        self.assertEqual(SourceDocument.objects.get().status, 'failed')

    @override_settings(ANTHROPIC_API_KEY='')
    def test_without_a_key_confident_ocr_still_works_at_text_price(self):
        ok = {'ok': True, 'doc_type': 'cv', 'data': {'skills': []}, 'content': '', 'tokens': 1, 'error': None}
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=''), \
             mock.patch('apps.cv_builder.views.intake.extract.ocr_with_confidence', return_value=('clean english text ' * 10, 91.0, 40)), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=ok):
            body = self._post('cv.jpg', jpeg()).json()
        self.assertTrue(body['ok'], body)
        self.assertEqual(self._balance(), 90)
        SourceDocument.objects.get().purge_file()

    def test_unopenable_image_is_refused_and_refunded(self):
        body = self._post('broken.jpg', b'this is not a jpeg at all').json()
        self.assertFalse(body['ok'])
        self.assertEqual(self._balance(), 100)

    def test_failed_documents_do_not_count_toward_the_limit_or_appear_in_review(self):
        for i in range(8):
            SourceDocument.objects.create(user=self.user, batch=self.batch, original_name=f'{i}.jpg', status='failed')
        ok = {'ok': True, 'doc_type': 'cv', 'data': {'personal': {'full_name': 'A'}}, 'content': '', 'tokens': 1, 'error': None}
        with mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=ok):
            r = self.client.post(self.url, {'batch': str(self.batch), 'consent': '1', 'text': 'Some pasted resume text'})
        self.assertTrue(r.json()['ok'])
        review = self.client.get(reverse('cv_builder:intake_review', args=[self.batch]))
        self.assertEqual(len(review.context['docs']), 1)

    @override_settings(**KEY)
    def test_start_page_shows_prices(self):
        r = self.client.get(reverse('cv_builder:start'))
        self.assertEqual(r.context['costs'], {'intake_doc': 10, 'intake_vision': 15, 'intake_voice': r.context['costs']['intake_voice']})
        self.assertTrue(r.context['vision_enabled'])
