from django.test import TestCase, override_settings



class VisionOcrTests(TestCase):
    """Scanned PDFs and photos are transcribed by the AI; Tesseract is only the fallback."""

    def _scanned_pdf(self, pages=1):
        import fitz
        doc = fitz.open()
        for _ in range(pages):
            doc.new_page().draw_rect(fitz.Rect(50, 50, 300, 200), fill=(0.8, 0.8, 0.8))   # shapes only: no text layer
        return doc.tobytes()

    @override_settings(DEEPSEEK_API_KEY='k')
    def test_scanned_pdf_is_read_with_vision_in_batches(self):
        from unittest import mock
        from apps.ocr_tools import services
        ok = lambda text: {'ok': True, 'content': text, 'tokens': 1, 'finish': 'stop', 'error': None}
        with mock.patch('apps.credits.llm.chat', side_effect=[ok('page one'), ok('page five')]) as chat, \
             mock.patch.object(services, '_ocr_scanned_pdf_with_tesseract') as tess:
            res = services.extract_text_from_document('scan.pdf', self._scanned_pdf(6), 'auto')
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['text'], 'page one\n\npage five')
        self.assertEqual([len(c.kwargs['images']) for c in chat.call_args_list], [4, 2])
        self.assertEqual(chat.call_args.kwargs['service_key'], 'ocr_extract')
        tess.assert_not_called()

    @override_settings(DEEPSEEK_API_KEY='k')
    def test_falls_back_to_tesseract_when_vision_fails(self):
        from unittest import mock
        from apps.ocr_tools import services
        bad = {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': 'x', 'code': 'http_500'}
        with mock.patch('apps.credits.llm.chat', return_value=bad), \
             mock.patch.object(services, '_ocr_scanned_pdf_with_tesseract', return_value='local text'):
            res = services.extract_text_from_document('scan.pdf', self._scanned_pdf(), 'auto')
        self.assertEqual((res['ok'], res['text']), (True, 'local text'))

    @override_settings(DEEPSEEK_API_KEY='')
    def test_without_a_key_local_ocr_is_used(self):
        from unittest import mock
        from apps.ocr_tools import services
        with mock.patch('apps.credits.llm.chat') as chat, \
             mock.patch.object(services, '_ocr_scanned_pdf_with_tesseract', return_value='local text'):
            res = services.extract_text_from_document('scan.pdf', self._scanned_pdf(), 'auto')
        chat.assert_not_called()
        self.assertEqual(res['text'], 'local text')


class UploaderTests(TestCase):
    """The upload page offers drag & drop and the server refuses a bad file before anything is charged."""

    def setUp(self):
        from apps.credits.tests import make_user
        self.user = make_user('ocrup', balance=1000)
        self.client.force_login(self.user)

    def _post(self, name, data):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.urls import reverse
        return self.client.post(reverse('ocr_tools:extract'), {'document': SimpleUploadedFile(name, data), 'language_hint': 'auto'}).json()

    def _balance(self):
        from apps.credits.models import UserCredits
        return UserCredits.objects.get(user=self.user).balance

    def test_page_has_the_drop_zone_and_the_limits(self):
        from django.urls import reverse
        html = self.client.get(reverse('ocr_tools:extract')).content.decode()
        self.assertIn('id="dropZone"', html)
        self.assertIn('accept=".pdf,.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp,image/*"', html)
        self.assertIn('max 10 MB', html)

    def test_too_large_or_empty_files_are_refused_without_charging(self):
        from unittest import mock
        from apps.ocr_tools import views
        from apps.ocr_tools.models import OCRJob
        with mock.patch.object(views, 'MAX_FILE_MB', 0.001):                 # ~1 KB, so the test upload stays small
            r = self._post('scan.png', b'x' * 2048)
        self.assertFalse(r['ok'])
        self.assertIn('too large', r['error'])
        r = self._post('scan.png', b'')
        self.assertFalse(r['ok'])
        self.assertEqual((self._balance(), OCRJob.objects.count()), (1000, 0))
        self.assertTrue(self._post('scan.png', b'x' * 100)['ok'])
        self.assertEqual(OCRJob.objects.count(), 1)
