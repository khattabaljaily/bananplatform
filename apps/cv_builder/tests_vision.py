import base64
import io
import json
import os
from decimal import Decimal
from unittest import mock
import uuid

import fitz
import requests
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
KEY = dict(DEEPSEEK_API_KEY='sk-test', DEEPSEEK_MODEL='deepseek-flash')
KEY_EXAGGERATED_PRICES = dict(KEY, DEEPSEEK_PEAK_HOURS_UTC=[],
                              AI_PRICING_USD_PER_M={'deepseek-flash': {'input': 1.0, 'cache_hit': 0.1, 'output': 2.0}})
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


def api_reply(text, finish='stop', inp=3000, out=900, status=200):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = {'choices': [{'message': {'content': text}, 'finish_reason': finish}],
                              'usage': {'prompt_tokens': inp, 'completion_tokens': out, 'total_tokens': inp + out}}
    resp.raise_for_status.side_effect = None if status < 400 else requests.HTTPError(response=resp)
    return resp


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


class MrzScreeningTests(TestCase):
    def _passport_pdf(self, width=1240, height=1754, font=20):
        from PIL import ImageDraw, ImageFont
        im = Image.new('RGB', (width, height), (235, 235, 230))
        draw = ImageDraw.Draw(im)
        font_path = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'      # present on the Linux servers
        if not os.path.exists(font_path):
            self.skipTest('DejaVu Sans Mono font is not installed')
        f = ImageFont.truetype(font_path, font)
        y = height - int(height * 0.12)
        for i, line in enumerate(MRZ.splitlines()):
            draw.text((70, y + i * font * 1.6), line, font=f, fill=(20, 20, 20))
        buf = io.BytesIO(); im.save(buf, 'JPEG', quality=60)
        doc = fitz.open(); page = doc.new_page(width=595, height=842); page.insert_image(page.rect, stream=buf.getvalue())
        return doc.tobytes()

    def test_scanned_passport_pdf_is_recognised_and_parsed_locally(self):
        from .intake.passport import parse_mrz
        text = extract.mrz_text('passport.pdf', self._passport_pdf())
        self.assertTrue(looks_like_passport(text, from_image=True))
        self.assertEqual(parse_mrz(text, lenient=True)['full_name'], 'Anna Maria Eriksson')

    def test_ocr_debris_in_the_name_line_is_cleaned(self):
        from .intake.passport import parse_mrz
        noisy = "P<UTOERIKSSON<<ANNA<MARIA<ceccccaccccecccc<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"
        self.assertEqual(parse_mrz(noisy, lenient=True)['full_name'], 'Anna Maria Eriksson')

    def test_a_resume_pdf_has_no_mrz(self):
        self.assertFalse(looks_like_passport(extract.mrz_text('cv.pdf', scanned_pdf()), from_image=True))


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
        with mock.patch('apps.credits.llm.requests.post', side_effect=error, return_value=reply) as post:
            res = vision.read_document([jpeg(), jpeg()], 'cert.jpg')
        return res, post

    def test_request_shape_result_and_cost(self):
        res, post = self._run(api_reply(json.dumps({'doc_type': 'academic', **CERT})))
        self.assertTrue(res['ok'])
        self.assertEqual((res['doc_type'], res['data']), ('academic', CERT))
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['model'], 'deepseek-flash')
        self.assertEqual(payload['thinking'], {'type': 'disabled'})
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer sk-test')
        self.assertEqual(payload['messages'][0]['role'], 'system')
        self.assertIn('passport', payload['messages'][0]['content'].lower())      # privacy instruction present
        self.assertIn('Never invent', payload['messages'][0]['content'])
        parts = payload['messages'][1]['content']
        self.assertEqual([p['type'] for p in parts], ['image_url', 'image_url', 'text'])
        url = parts[0]['image_url']['url']
        self.assertTrue(url.startswith('data:image/jpeg;base64,'))
        self.assertTrue(base64.b64decode(url.split(',', 1)[1]).startswith(b'\xff\xd8'))
        row = AIUsage.objects.get()
        self.assertEqual((row.prompt_tokens, row.completion_tokens, row.success), (3000, 900, True))
        self.assertEqual(row.cost_usd, Decimal('0.004800'))     # 3000*1 + 900*2 per million

    def test_model_flags_identity_document(self):
        res, _ = self._run(api_reply('{"doc_type": "passport", "identity": {"full_name": "A B", "gender": "male", "passport_number": "X1"}}'))
        self.assertEqual((res['ok'], res['doc_type'], res['data']), (True, 'passport', {'identity': {'full_name': 'A B', 'gender': 'male'}}))

    def test_json_wrapped_in_text_is_parsed(self):
        res, _ = self._run(api_reply('Here you go:\n```json\n' + json.dumps({'doc_type': 'cv', 'skills': []}) + '\n```'))
        self.assertTrue(res['ok'])

    def test_errors_become_friendly_messages_and_failed_usage(self):
        cases = [
            (dict(reply=api_reply('', status=429)), 'busy'),
            (dict(reply=api_reply('', status=400)), 'could not be processed'),
            (dict(reply=api_reply('', status=500)), 'problem'),
            (dict(error=requests.Timeout()), 'timed out'),
            (dict(error=requests.ConnectionError('sk-test leaked?')), 'problem'),
        ]
        with mock.patch('apps.credits.llm.time.sleep'):
            for kw, fragment in cases:
                res, _ = self._run(**kw)
                self.assertFalse(res['ok'])
                self.assertIn(fragment, res['error'])
                self.assertNotIn('sk-test', res['error'])
        self.assertEqual(AIUsage.objects.filter(success=False).count(), len(cases))

    def test_truncation_and_bad_json(self):
        for reply, fragment in ((api_reply('{"doc_type":', finish='length'), 'too long'),
                                (api_reply('sorry, cannot'), 'understand')):
            res, _ = self._run(reply)
            self.assertFalse(res['ok'])
            self.assertIn(fragment, res['error'])

    def test_scanned_pdf_charged_as_text_document_still_gets_vision_limits(self):
        """Regression: inside an `intake_doc` charge the image limit was 0, so every scanned PDF failed before sending."""
        from apps.credits.usage import usage_context
        user = User.objects.create_user(username='ctx', email='c@example.com', password=PW)
        with usage_context(user, 'intake_doc'):
            res, post = self._run(api_reply(json.dumps({'doc_type': 'academic', **CERT})))
        self.assertTrue(res['ok'], res)
        post.assert_called_once()
        self.assertEqual(AIUsage.objects.get().service_key, 'intake_doc')

    @override_settings(DEEPSEEK_API_KEY='')
    def test_disabled_without_key(self):
        self.assertFalse(vision.is_enabled())


class VisionUploadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='vu', email='vu@example.com', password=PW)
        for key, cost in (('intake_doc', 12), ('intake_vision', 18)):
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
        self.assertEqual(self._balance(), 82)                # 18 points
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
        self.assertEqual(self._balance(), 82)                # 12 up front + 6 top-up = 18 total, not 30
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
             mock.patch('apps.credits.llm.requests.post') as post:
            body = self._post('passport.jpg', jpeg()).json()
        rd.assert_not_called()
        post.assert_not_called()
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

    @override_settings(DEEPSEEK_API_KEY='')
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

    @override_settings(DEEPSEEK_API_KEY='')
    def test_without_a_key_confident_ocr_still_works_at_text_price(self):
        ok = {'ok': True, 'doc_type': 'cv', 'data': {'skills': []}, 'content': '', 'tokens': 1, 'error': None}
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value=''), \
             mock.patch('apps.cv_builder.views.intake.extract.ocr_with_confidence', return_value=('clean english text ' * 10, 91.0, 40)), \
             mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=ok):
            body = self._post('cv.jpg', jpeg()).json()
        self.assertTrue(body['ok'], body)
        self.assertEqual(self._balance(), 88)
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
        self.assertEqual(r.context['costs'], {'intake_doc': 12, 'intake_vision': 18, 'intake_voice': r.context['costs']['intake_voice']})
        self.assertTrue(r.context['vision_enabled'])
