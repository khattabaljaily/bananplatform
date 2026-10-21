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
