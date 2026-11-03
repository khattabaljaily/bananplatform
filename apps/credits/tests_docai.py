"""The document services through enjaz-docai: the price of a document is shown first and charged only once the customer
confirms that exact price; a document pays for what it is worth in dense pages; the owner's profit rule holds."""
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from enjaz_docai import pricing

from apps.translator.models import Translation

from . import docai_bridge
from .models import UserCredits
from .tests import docx_upload, make_user

_NO_NETWORK = mock.patch('apps.credits.docai_bridge.count_tokens', side_effect=pricing.estimate_tokens)


def setUpModule():
    _NO_NETWORK.start()


def tearDownModule():
    _NO_NETWORK.stop()


def balance(user):
    return UserCredits.objects.get(user=user).balance


def text_pdf(pages=1, lines=40):
    """A PDF with a text layer; every line differs (lines repeated on every page, digits aside, are dropped as headers)."""
    import fitz
    doc = fitz.open()
    words = ['rent', 'office', 'tenant', 'landlord', 'deposit', 'notice', 'repair', 'insurance', 'parking', 'keys']
    for page in range(pages):
        text = '\n'.join(f'Clause {words[page % 10]} {words[n % 10]} {words[(n // 10) % 10]}: the tenant pays the '
                         f'{words[(n + page) % 10]} of the {words[(n * 3) % 10]} before the {words[(n * 7) % 10]}.'
                         for n in range(lines))
        doc.new_page(width=595, height=842).insert_text((40, 60), text, fontsize=9)
    return doc.tobytes()


def scan_pdf(pages=1):
    import fitz
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page().draw_rect(fitz.Rect(50, 50, 300, 200), fill=(0.8, 0.8, 0.8))     # no text layer
    return doc.tobytes()


def upload(data, name='doc.pdf'):
    return SimpleUploadedFile(name, data, content_type='application/pdf')


@override_settings(ANTHROPIC_API_KEY='k', RQ_REDIS_URL='')
class QuoteThenConfirmTests(TestCase):
    def setUp(self):
        self.user = make_user('q', balance=100000)
        self.client.force_login(self.user)
        self.url = reverse('translator:translate')

    def _post(self, data, quality='standard', target='ar', confirm=None):
        body = {'document': upload(data), 'quality': quality, 'source_lang': 'en', 'target_lang': target}
        if confirm is not None:
            body['confirm'] = confirm
        return self.client.post(self.url, body).json()

    def test_the_price_comes_first_and_nothing_is_charged(self):
        r = self._post(text_pdf(2))
        self.assertTrue(r['ok'] and r['quote'], r)
        self.assertEqual((r['pages'], balance(self.user), Translation.objects.count()), (2, 100000, 0))
        self.assertTrue(r['cost_label'].startswith('$'))

    def test_only_the_exact_price_shown_is_charged(self):
        price = self._post(text_pdf(2))['cost']
        wrong = self._post(text_pdf(2), confirm=price - 1)                 # not the price shown: asked again, nothing charged
        self.assertTrue(wrong['quote'])
        self.assertEqual(balance(self.user), 100000)
        r = self._post(text_pdf(2), confirm=price)
        self.assertTrue(r['ok'] and 'pk' in r, r)
        job = Translation.objects.get(pk=r['pk'])
        self.assertEqual((balance(self.user), job.credits_used, job.page_count), (100000 - price, price, 2))

    def test_a_light_document_costs_less_than_a_scan_of_the_same_pages(self):
        light = docai_bridge.quote('ocr_extract', docai_bridge.size_of_pdf(text_pdf(2, lines=5)))['points']
        scan = docai_bridge.quote('ocr_extract', docai_bridge.size_of_pdf(scan_pdf(2)))['points']
        self.assertLess(light, scan)
        self.assertEqual(scan, 2 * docai_bridge.page_price_points('ocr_extract'))   # a scan: two dense pages

    def test_writing_arabic_costs_more_than_reading_it(self):
        into_ar = self._post(text_pdf(2), target='ar')['cost']
        into_en = self.client.post(self.url, {'document': upload(text_pdf(2)), 'quality': 'standard',
                                              'source_lang': 'fr', 'target_lang': 'en'}).json()['cost']
        self.assertGreater(into_ar, into_en)

    def test_two_options_never_cost_the_same(self):
        prices = [self._post(text_pdf(2), quality=q)['cost'] for q in ('standard', 'formatted', 'premium')]
        self.assertEqual(prices, sorted(set(prices)))
        prices = [docai_bridge.page_price_points(k) for k in ('summarize', 'summarize_pdf', 'summarize_premium')]
        self.assertEqual(prices, sorted(set(prices)))

    def test_more_than_ten_pages_is_refused_before_any_price(self):
        r = self._post(text_pdf(11))
        self.assertFalse(r['ok'])
        self.assertNotIn('quote', r)
        self.assertEqual(balance(self.user), 100000)

    def test_a_blocked_customer_learns_it_before_any_price(self):
        with mock.patch('apps.credits.guards.blocked_reason', return_value='budget_exhausted'):
            r = self.client.post(self.url, {'document': upload(text_pdf(1)), 'quality': 'standard',
                                            'source_lang': 'en', 'target_lang': 'ar'})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()['error_code'], 'budget_exhausted')

    def test_a_docx_is_cut_in_dense_pages(self):
        r = self.client.post(self.url, {'document': docx_upload('\n\n'.join(['word ' * 1500] * 4)), 'quality': 'standard',
                                        'source_lang': 'en', 'target_lang': 'ar'}).json()
        self.assertTrue(r['quote'])
        self.assertGreater(r['pages'], 1)


class PriceRuleTests(TestCase):
    """Owner's rule (2026-11-03): after every cost (AI, failed runs, card fees, taxes) the net profit is half the total."""

    def test_the_price_of_a_dense_page_leaves_half_the_total_cost_as_profit(self):
        rules = docai_bridge._rules()
        for key in docai_bridge.SERVICES:
            cost = pricing.cost_usd(docai_bridge.SERVICES[key])
            price = Decimal(docai_bridge.page_price_points(key)) / 1000
            total = cost * (1 + rules['failures']) + price * (rules['card_fees'] + rules['tax'])
            self.assertGreaterEqual(price - total, total * rules['profit'], key)
            self.assertLess(price - total - total * rules['profit'], Decimal('0.002'), key)   # rounded up to a point only

    def test_every_document_service_runs_on_opus_and_is_priced_by_the_document(self):
        from . import limits, pricing as floors
        for key in docai_bridge.SERVICES:
            self.assertEqual(limits.LIMITS[key].model, 'claude-opus-5-5', key)
            self.assertIsNone(floors.floor_points(key), key)


class TokenCountTests(TestCase):
    @override_settings(ANTHROPIC_API_KEY='')
    def test_without_a_key_the_local_estimate_is_used(self):
        _NO_NETWORK.stop()
        try:
            with mock.patch('anthropic.Anthropic') as client:
                self.assertEqual(docai_bridge.count_tokens('عقد ' * 50), pricing.estimate_tokens('عقد ' * 50))
            client.assert_not_called()
        finally:
            _NO_NETWORK.start()

    @override_settings(ANTHROPIC_API_KEY='k')
    def test_with_a_key_the_free_counter_is_asked_once_then_cached(self):
        from django.core.cache import cache
        cache.clear()
        _NO_NETWORK.stop()
        try:
            with mock.patch('anthropic.Anthropic') as client:
                client.return_value.messages.count_tokens.return_value = mock.Mock(input_tokens=208)
                self.assertEqual(docai_bridge.count_tokens('some text'), 200)
                self.assertEqual(docai_bridge.count_tokens('some text'), 200)
            self.assertEqual(client.return_value.messages.count_tokens.call_count, 1)
        finally:
            _NO_NETWORK.start()
