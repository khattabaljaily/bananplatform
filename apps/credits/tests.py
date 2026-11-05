import json
from decimal import Decimal
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import limits, llm, pricing
from .charging import InsufficientCredits, charged, job_run
from .models import SERVICE_COST_DEFAULTS, AIUsage, ServiceCost, UserCredits
from . import docai_bridge
from .usage import usage_context
from .utils import check_and_deduct, get_service_cost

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

User = get_user_model()


def docx_upload(text, name='doc.docx'):
    """A .docx upload whose paragraphs are the blank-line separated parts of `text`."""
    import io
    from django.core.files.uploadedfile import SimpleUploadedFile
    from docx import Document
    doc = Document()
    for para in text.split('\n\n'):
        doc.add_paragraph(para)
    buf = io.BytesIO()
    doc.save(buf)
    return SimpleUploadedFile(name, buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
PW = 'StrongPass123!456'


def reply(content='ok', tokens=100):
    r = mock.Mock(status_code=200)
    r.raise_for_status.return_value = None
    r.json.return_value = {'choices': [{'message': {'content': content}}],
                           'usage': {'prompt_tokens': 60, 'completion_tokens': 40, 'total_tokens': tokens}}
    return r


def make_user(name, balance=100, **extra):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password=PW, **extra)
    credits, _ = UserCredits.objects.get_or_create(user=user)
    credits.balance = balance
    credits.save()
    return user


def balance(user):
    return UserCredits.objects.get(user=user).balance


# ───────────────────────── unified LLM client ─────────────────────────
@override_settings(DEEPSEEK_API_KEY='k', DEEPSEEK_MODEL='deepseek-flash')
class LLMClientTests(TestCase):
    def setUp(self):
        self.user = make_user('llm')

    def _call(self, *a, **kw):
        with mock.patch('apps.credits.llm.requests.post', return_value=reply()) as post:
            res = llm.chat(*a, **kw)
        return res, post

    def test_output_cap_comes_from_the_service_limit(self):
        with usage_context(self.user, 'headline'):
            res, post = self._call('s', 'u', max_tokens=99999)
        self.assertTrue(res['ok'])
        self.assertEqual(post.call_args.kwargs['json']['max_tokens'], limits.LIMITS['headline'].out_tokens)

    def test_smaller_explicit_cap_is_respected_and_default_applies_outside_services(self):
        with usage_context(self.user, 'headline'):
            _, post = self._call('s', 'u', max_tokens=50)
        self.assertEqual(post.call_args.kwargs['json']['max_tokens'], 50)
        _, post = self._call('s', 'u')
        self.assertEqual(post.call_args.kwargs['json']['max_tokens'], 2000)       # LLM_DEFAULT_MAX_TOKENS

    def test_oversized_input_is_refused_without_calling_the_provider(self):
        big = 'x' * int(limits.LIMITS['headline'].in_tokens * 2.5 + 100)
        with usage_context(self.user, 'headline'):
            res, post = self._call('s', big)
        self.assertFalse(res['ok'])
        post.assert_not_called()
        self.assertEqual(AIUsage.objects.count(), 0)

    def test_call_limit_per_charge_and_per_unit(self):
        with usage_context(self.user, 'headline'):                    # calls=1
            self.assertTrue(self._call('s', 'u')[0]['ok'])
            second, post = self._call('s', 'u')
        self.assertFalse(second['ok'])
        post.assert_not_called()
        with mock.patch.dict(limits.LIMITS, {'multi': limits.Limit(in_tokens=100, out_tokens=100, max_units=5)}), \
                usage_context(self.user, 'multi', units=3):           # 1 call per unit
            results = [self._call('s', 'u')[0]['ok'] for _ in range(4)]
        self.assertEqual(results, [True, True, True, False])

    def test_usage_is_recorded_with_service_and_user(self):
        with usage_context(self.user, 'headline'):
            self._call('s', 'u')
        row = AIUsage.objects.get()
        self.assertEqual((row.user, row.service_key, row.prompt_tokens, row.completion_tokens), (self.user, 'headline', 60, 40))
        self.assertGreater(row.cost_usd, 0)

    def test_retry_once_on_transient_error_then_succeed(self):
        bad = mock.Mock(status_code=503)
        with mock.patch('apps.credits.llm.requests.post', side_effect=[bad, reply()]) as post, \
             mock.patch('apps.credits.llm.time.sleep'):
            res = llm.chat('s', 'u')
        self.assertTrue(res['ok'])
        self.assertEqual(post.call_count, 2)

    def test_timeout_and_http_error_are_reported_and_recorded(self):
        with mock.patch('apps.credits.llm.requests.post', side_effect=requests.Timeout), mock.patch('apps.credits.llm.time.sleep'):
            self.assertFalse(llm.chat('s', 'u')['ok'])
        err = mock.Mock(status_code=400)
        err.raise_for_status.side_effect = requests.HTTPError(response=err)
        with mock.patch('apps.credits.llm.requests.post', return_value=err):
            self.assertEqual(llm.chat('s', 'u')['code'], 'http_400')
        self.assertEqual(AIUsage.objects.filter(success=False).count(), 2)

    @override_settings(DEEPSEEK_API_KEY='')
    def test_no_key_means_no_request(self):
        with mock.patch('apps.credits.llm.requests.post') as post:
            self.assertFalse(llm.chat('s', 'u')['ok'])
        post.assert_not_called()


# ───────────────────────── pricing floors ─────────────────────────
class PricingTests(TestCase):
    def test_every_priced_service_declares_limits(self):
        self.assertEqual([k for k in SERVICE_COST_DEFAULTS if k not in limits.LIMITS], [])

    def test_floor_formula(self):
        cost = pricing.max_cost_usd('headline')
        # 600 in + 150 out tokens at DeepSeek's PEAK price (2 × off-peak)
        self.assertEqual(cost, (Decimal(600) * Decimal('0.15') + Decimal(150) * Decimal('0.60')) * 2 / 1_000_000)
        self.assertEqual(pricing.multiplier(), Decimal('1.1') * Decimal('1.1') * Decimal('1.3'))
        self.assertEqual(pricing.floor_usd('headline'), cost * pricing.multiplier())
        self.assertGreaterEqual(pricing.floor_points('headline'), 1)

    def test_floor_covers_the_worst_case_with_margin_for_every_service(self):
        for key in limits.LIMITS:
            if limits.LIMITS[key].density_priced:          # a document service: priced by the document (docai_bridge)
                self.assertIsNone(pricing.floor_points(key), key)
                continue
            floor_usd = Decimal(pricing.floor_points(key)) / pricing.POINTS_PER_DOLLAR
            self.assertGreaterEqual(floor_usd, pricing.max_cost_usd(key) * Decimal('1.30'), key)   # at least the 30% profit

    def test_floor_follows_provider_price_changes(self):
        before = pricing.floor_points('ats_score')
        with override_settings(AI_PRICING_USD_PER_M={'deepseek-flash': {'input': 1.5, 'cache_hit': 0.03, 'output': 6.0, 'peak_multiplier': 2}}):
            after = pricing.floor_points('ats_score')
        self.assertGreater(after, before * 5)

    def test_unknown_model_is_priced_conservatively(self):
        with override_settings(AI_PRICING_USD_PER_M={}):
            self.assertGreater(pricing.max_cost_usd('ats_score'), Decimal('0.01'))

    def test_ocr_services_are_priced_by_the_page_from_enjaz_docai(self):
        from . import docai_bridge
        from .models import default_cost
        for key in ('ocr_extract', 'pdf_to_word_cleaner'):
            self.assertIsNone(pricing.floor_points(key), key)
            self.assertEqual(default_cost(key), docai_bridge.page_price_points(key), key)
            self.assertGreater(default_cost(key), 50, key)        # Claude Opus reads every page: a real price

    def test_voice_floor_includes_the_audio_cost(self):
        with override_settings(STT_PROVIDER='', STT_PRICING_USD_PER_MIN={'a': 0.006, 'b': 0.002}):
            with_audio = pricing.max_cost_usd('intake_voice')
        self.assertGreater(with_audio, Decimal('0.018'))                # 3 min at the most expensive known rate

    def test_get_cost_never_goes_below_the_floor(self):
        ServiceCost.objects.update_or_create(service_key='ats_score', defaults={'service_name': 'x', 'base_cost': 1})
        self.assertEqual(get_service_cost('ats_score'), pricing.floor_points('ats_score'))
        ServiceCost.objects.filter(service_key='ats_score').update(base_cost=500)
        self.assertEqual(get_service_cost('ats_score'), 500)         # a higher configured price wins

    def test_a_document_service_costs_its_fixed_price_and_its_dense_pages(self):
        from . import docai_bridge
        ServiceCost.objects.update_or_create(service_key='translate', defaults={'service_name': 'x', 'base_cost': 30})
        self.assertEqual(get_service_cost('translate'), 30)                       # the admin's price of a dense page, no floor
        fixed = docai_bridge.fixed_points('translate')
        dense = lambda pages: {'pages': pages, 'text_tokens': None, 'script': ''}   # noqa: E731  (a scan: dense pages)
        self.assertEqual(docai_bridge.quote('translate', dense(1))['points'], fixed + 30)
        self.assertEqual(docai_bridge.quote('translate', dense(3))['points'], fixed + 90)
        self.assertEqual(docai_bridge.quote('translate', dense(40))['points'], fixed + 300)   # never past 10 pages

    def test_single_unit_services_ignore_units(self):
        self.assertEqual(get_service_cost('headline', 7), get_service_cost('headline', 1))

    def test_check_and_deduct_charges_the_floor_price(self):
        user = make_user('fl', balance=1000)
        ServiceCost.objects.update_or_create(service_key='ats_score', defaults={'service_name': 'x', 'base_cost': 1})
        r = check_and_deduct(user, 'ats_score')
        self.assertEqual(r['cost'], pricing.floor_points('ats_score'))
        self.assertEqual(balance(user), 1000 - r['cost'])

    def test_admin_cannot_save_a_price_below_the_floor(self):
        admin = User.objects.create_superuser(username='adm', email='adm@example.com', password=PW)
        self.client.force_login(admin)
        ServiceCost.objects.update_or_create(service_key='ats_score', defaults={'service_name': 'x', 'base_cost': 50})
        url = reverse('credits:admin_update_service_cost')
        floor = pricing.floor_points('ats_score')
        post = lambda cost: self.client.post(url, json.dumps({'service_key': 'ats_score', 'cost': cost}), content_type='application/json')
        self.assertEqual(post(floor - 1).status_code, 400)
        self.assertEqual(ServiceCost.objects.get(service_key='ats_score').base_cost, 50)
        self.assertEqual(post(floor).status_code, 200)

    def test_points_per_dollar_is_fixed(self):
        admin = User.objects.create_superuser(username='adm2', email='adm2@example.com', password=PW)
        self.client.force_login(admin)
        r = self.client.post(reverse('credits:admin_update_config'), json.dumps({'points_per_dollar': 500, 'new_user_gift': 50}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)


# ───────────────────────── charge / refund helpers ─────────────────────────
class ChargingTests(TestCase):
    def setUp(self):
        self.user = make_user('chg', balance=100)
        ServiceCost.objects.update_or_create(service_key='summary', defaults={'service_name': 's', 'base_cost': 10})

    def test_success_keeps_the_charge_and_links_usage(self):
        with charged(self.user, 'summary') as ch:
            with mock.patch('apps.credits.llm.requests.post', return_value=reply()), override_settings(DEEPSEEK_API_KEY='k'):
                llm.chat('s', 'u')
            ch.success()
        self.assertEqual(balance(self.user), 90)
        row = AIUsage.objects.get()
        self.assertEqual((row.service_key, row.points_charged), ('summary', 10))

    def test_not_declaring_success_refunds(self):
        with charged(self.user, 'summary'):
            pass
        self.assertEqual(balance(self.user), 100)

    def test_exception_refunds_and_propagates(self):
        with self.assertRaises(ValueError):
            with charged(self.user, 'summary'):
                raise ValueError('boom')
        self.assertEqual(balance(self.user), 100)

    def test_insufficient_balance_raises_and_charges_nothing(self):
        UserCredits.objects.filter(user=self.user).update(balance=5)
        with self.assertRaises(InsufficientCredits) as cm:
            with charged(self.user, 'summary'):
                self.fail('must not run')
        self.assertEqual((cm.exception.cost, cm.exception.balance), (10, 5))
        self.assertEqual(balance(self.user), 5)

    def test_free_period_users_are_never_charged_or_refunded(self):
        UserCredits.objects.filter(user=self.user).update(free_until=timezone.now() + timezone.timedelta(days=1))
        with charged(self.user, 'summary') as ch:
            ch.success()
        with charged(self.user, 'summary'):
            pass
        self.assertEqual(balance(self.user), 100)

    def test_superuser_is_never_charged_or_refunded(self):
        root = make_user('root', balance=100, is_superuser=True)
        with charged(root, 'summary'):
            pass
        self.assertEqual(balance(root), 100)

    def test_job_run_refunds_what_was_paid_earlier_unless_successful(self):
        UserCredits.objects.filter(user=self.user).update(balance=50)
        with job_run(self.user, 'summary', paid=10):
            pass
        self.assertEqual(balance(self.user), 60)
        with job_run(self.user, 'summary', paid=10) as run:
            run.success()
        self.assertEqual(balance(self.user), 60)
        with self.assertRaises(RuntimeError):
            with job_run(self.user, 'summary', paid=10):
                raise RuntimeError
        self.assertEqual(balance(self.user), 70)

    def test_refund_is_recorded_as_a_refund_transaction(self):
        with charged(self.user, 'summary'):
            pass
        from .models import PointsTransaction
        rows = PointsTransaction.objects.filter(user=self.user).exclude(action='gift').values_list('action', 'delta')
        self.assertEqual(list(rows), [('refund', 10), ('ai_service', -10)])


# ───────────────────────── every app refunds when the AI fails ─────────────────────────
@override_settings(DEEPSEEK_API_KEY='k')
class AppRefundTests(TestCase):
    """Step 1 charges and creates a job; step 2 runs the AI. A failed run must give the points back."""

    FLOWS = [
        # name, step-1 url, step-1 data, service key, patched service call, do-url name, model attr
        ('summarizer', 'summarizer:summarize', {'input_type': 'paste', 'paste_text': 'word ' * 60, 'length': 'short', 'output_lang': 'en'},
         'summarize', 'apps.summarizer.views.services.summarize_document', 'summarizer:do_summarize'),
        ('translator', 'translator:translate', {'document': lambda: docx_upload('hello world ' * 20), 'source_lang': 'en', 'target_lang': 'ar'},
         'translate', 'apps.translator.views.services.translate_document', 'translator:do_translate'),
        ('cv_analyzer', 'cv_analyzer:analyze', {'pasted_text': 'Experienced engineer ' * 10, 'job_title': 'Dev'},
         'cv_analyze', 'apps.cv_analyzer.views.services.analyze_cv', 'cv_analyzer:do_analyze'),
        ('comparator', 'comparator:compare', {'device_a': 'iPhone 15', 'device_b': 'Galaxy S24'},
         'compare', 'apps.comparator.views.services.compare_devices', 'comparator:do_compare'),
        ('car_comparator', 'car_comparator:compare', {'car_a': 'Toyota Camry', 'car_b': 'Honda Accord'},
         'car_compare', 'apps.car_comparator.views.services.compare_cars', 'car_comparator:do_compare'),
    ]

    def setUp(self):
        self.user = make_user('app', balance=1000)
        self.client.force_login(self.user)

    def _step1(self, url_name, data):
        data = {k: (v() if callable(v) else v) for k, v in data.items()}      # upload files are single-use
        r = self.client.post(reverse(url_name), data)
        self.assertEqual(r.status_code, 200, r.content[:200])
        body = r.json()
        self.assertTrue(body['ok'], body)
        return body

    def test_failed_run_refunds_and_successful_run_does_not(self):
        for app, url, data, key, target, do_name in self.FLOWS:
            with self.subTest(app=app):
                UserCredits.objects.filter(user=self.user).update(balance=1000)
                body = self._step1(url, data)
                price = 1000 - balance(self.user)                 # a document is priced by its pages (docai_bridge)
                self.assertGreater(price, 0, app)
                if key not in docai_bridge.SERVICES:
                    self.assertEqual(price, get_service_cost(key), app)
                do_url = reverse(do_name, args=[body['pk']])
                with mock.patch(target, return_value={'ok': False, 'error': 'boom', 'content': ''}):
                    r = self.client.post(do_url)
                self.assertFalse(r.json()['ok'])
                self.assertEqual(balance(self.user), 1000, f'{app}: failed run must be refunded')
                # a second run of the failed job is impossible (it is no longer pending) → no double refund
                self.assertEqual(self.client.post(do_url).status_code, 404)
                self.assertEqual(balance(self.user), 1000)
                # now a successful one
                body = self._step1(url, data)
                with mock.patch(target, return_value={'ok': True, 'content': 'done', 'error': None}):
                    r = self.client.post(reverse(do_name, args=[body['pk']]))
                self.assertTrue(r.json()['ok'], (app, r.content[:200]))
                self.assertEqual(balance(self.user), 1000 - price)

    def test_exception_in_the_service_also_refunds(self):
        _, url, data, key, target, do_name = self.FLOWS[0]
        body = self._step1(url, data)
        with mock.patch(target, side_effect=RuntimeError('crash')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse(do_name, args=[body['pk']]))
        self.assertEqual(balance(self.user), 1000)

    def test_translator_bills_by_the_page_and_caps_document_size(self):
        small = 'hello world ' * 20
        big = '\n\n'.join(['word ' * 1500] * 4)            # ~6,000 words: several dense pages
        UserCredits.objects.filter(user=self.user).update(balance=100000)
        self._step1('translator:translate', {'document': lambda: docx_upload(small), 'source_lang': 'en', 'target_lang': 'ar'})
        one = 100000 - balance(self.user)
        UserCredits.objects.filter(user=self.user).update(balance=100000)
        body = self._step1('translator:translate', {'document': lambda: docx_upload(big), 'source_lang': 'en', 'target_lang': 'ar'})
        many = 100000 - balance(self.user)
        self.assertGreater(one, 0)
        self.assertGreater(many, one * 5)                  # a longer document pays for its pages
        from apps.translator.models import Translation
        self.assertGreater(Translation.objects.get(pk=body['pk']).page_count, 1)
        # a document longer than the pages a service reads is refused before anything is charged
        UserCredits.objects.filter(user=self.user).update(balance=100000)
        r = self.client.post(reverse('translator:translate'), {
            'document': docx_upload('\n\n'.join(['word ' * 1500] * 20)), 'source_lang': 'en', 'target_lang': 'ar'})
        self.assertFalse(r.json()['ok'])
        self.assertEqual(balance(self.user), 100000)

    @staticmethod
    def _claude(text='translated'):
        return mock.Mock(content=[mock.Mock(type='text', text=text)], stop_reason='end_turn',
                         usage=mock.Mock(input_tokens=1000, output_tokens=500, cache_creation_input_tokens=0, cache_read_input_tokens=0))

    @override_settings(ANTHROPIC_API_KEY='k')
    def test_a_translation_is_one_call_for_the_whole_document(self):
        big = '\n\n'.join(['ab ' * 1100] * 3)            # a .docx: its text goes to the model as a text document
        body = self._step1('translator:translate', {'document': lambda: docx_upload(big), 'source_lang': 'en', 'target_lang': 'ar'})
        with mock.patch('apps.credits.claude._complete', return_value=self._claude()) as create:
            r = self.client.post(reverse('translator:do_translate', args=[body['pk']]))
        self.assertTrue(r.json()['ok'], r.content[:200])
        self.assertEqual(create.call_count, 1)
        params = create.call_args.args[1]
        self.assertEqual((params['model'], params['max_tokens']), ('claude-opus-5-5', 28000))
        first, ask = params['messages'][0]['content'][0], params['messages'][0]['content'][-1]
        self.assertEqual((first['type'], first['source']['type']), ('document', 'text'))
        self.assertEqual(ask['text'], 'Translate this document from English into Arabic.')

    @override_settings(ANTHROPIC_API_KEY='k')
    def test_a_pdf_is_sent_as_it_is(self):
        import fitz
        from apps.credits.tests_docai import text_pdf
        from django.core.files.uploadedfile import SimpleUploadedFile
        body = self._step1('translator:translate', {
            'document': lambda: SimpleUploadedFile('a.pdf', text_pdf(2), content_type='application/pdf'),
            'source_lang': 'en', 'target_lang': 'ar'})
        with mock.patch('apps.credits.claude._complete', return_value=self._claude()) as create:
            self.client.post(reverse('translator:do_translate', args=[body['pk']]))
        block = create.call_args.args[1]['messages'][0]['content'][0]
        self.assertEqual((block['type'], block['source']['media_type']), ('document', 'application/pdf'))

    def test_one_huge_paragraph_is_split_instead_of_blowing_the_input_cap(self):
        from apps.translator import services
        chunks = services._chunk_text('word ' * 5000)           # a single 5000-word paragraph
        self.assertEqual(len(chunks), 4)
        self.assertTrue(all(len(c.split()) <= 1500 for c in chunks))
        self.assertEqual(sum(len(c.split()) for c in chunks), 5000)

    @override_settings(ANTHROPIC_API_KEY='k')
    def test_summarizer_service_call_goes_through_the_unified_client(self):
        from enjaz_docai import source
        from apps.summarizer import services
        with usage_context(self.user, 'summarize'), \
                mock.patch('apps.credits.claude._complete', return_value=self._claude('## Summary')) as create:
            res = services.summarize_document(source.from_text('some text ' * 30), 'short', 'en')
        self.assertTrue(res['ok'])
        self.assertEqual(res['content'], 'Summary')                          # standard: plain text
        params = create.call_args.args[1]
        self.assertEqual((params['model'], params['max_tokens']), ('claude-opus-5-5', 6000))
        row = AIUsage.objects.get()
        self.assertEqual((row.service_key, row.model), ('summarize', 'claude-opus-5-5'))


@override_settings(DEEPSEEK_API_KEY='k')
class ContractsAndLegacyCvTests(TestCase):
    def setUp(self):
        self.user = make_user('ct', balance=1000)
        self.client.force_login(self.user)

    def test_contract_generation_refunds_on_failure(self):
        from apps.contracts.models import Contract
        contract = Contract.objects.create(user=self.user, contract_type='service', language='en', party_a_name='A',
                                           party_b_name='B', contract_date='2026-01-01')
        UserCredits.objects.filter(user=self.user).update(balance=10000)
        price = get_service_cost('generate_contract')
        url = reverse('contracts:generate', args=[contract.pk])
        with mock.patch('apps.contracts.views.services.generate_contract', return_value={'ok': False, 'error': 'x', 'content': ''}):
            self.assertFalse(self.client.post(url).json()['ok'])
        self.assertEqual(balance(self.user), 10000)
        with mock.patch('apps.contracts.views.services.generate_contract', return_value={'ok': True, 'content': 'text', 'error': None}):
            self.assertTrue(self.client.post(url).json()['ok'])
        self.assertEqual(balance(self.user), 10000 - price)

    def test_contract_generation_with_low_balance_returns_402(self):
        from apps.contracts.models import Contract
        UserCredits.objects.filter(user=self.user).update(balance=1)
        contract = Contract.objects.create(user=self.user, contract_type='service', language='en', party_a_name='A',
                                           party_b_name='B', contract_date='2026-01-01')
        r = self.client.post(reverse('contracts:generate', args=[contract.pk]))
        self.assertEqual(r.status_code, 402)
        self.assertEqual(balance(self.user), 1)

    def test_linkedin_import_is_now_charged_and_goes_to_review(self):
        ok = {'ok': True, 'text': 'Layla Hassan, Marketing Manager at Gulf Retail ' * 5}
        extracted = {'ok': True, 'doc_type': 'linkedin', 'data': {'personal': {'full_name': 'Layla'}}, 'content': '', 'tokens': 1, 'error': None}
        price = get_service_cost('intake_doc')
        with mock.patch('apps.cv_builder.views.resumes.services.scrape_linkedin_profile', return_value=ok), \
             mock.patch('apps.cv_builder.views.resumes.services.extract_document', return_value=extracted):
            r = self.client.post(reverse('cv_builder:import_linkedin'), {'linkedin_url': 'https://linkedin.com/in/x'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/review/', r['Location'])
        self.assertEqual(balance(self.user), 1000 - price)
        from apps.cv_builder.models import Resume
        self.assertEqual(Resume.objects.count(), 0)          # nothing is created until the user confirms

    def test_linkedin_import_failure_refunds_and_creates_nothing(self):
        ok = {'ok': True, 'text': 'x' * 100}
        bad = {'ok': False, 'doc_type': 'other', 'data': {}, 'content': '', 'tokens': 0, 'error': 'down'}
        with mock.patch('apps.cv_builder.views.resumes.services.scrape_linkedin_profile', return_value=ok), \
             mock.patch('apps.cv_builder.views.resumes.services.extract_document', return_value=bad):
            r = self.client.post(reverse('cv_builder:import_linkedin'), {'linkedin_url': 'https://linkedin.com/in/x'})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn('/review/', r['Location'])
        self.assertEqual(balance(self.user), 1000)

    def test_cv_file_import_with_a_text_pdf_goes_to_review_and_scans_go_to_smart_start(self):
        import fitz
        from django.core.files.uploadedfile import SimpleUploadedFile
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Layla Hassan Marketing Manager ' * 10)
        good = SimpleUploadedFile('cv.pdf', doc.tobytes(), content_type='application/pdf')
        extracted = {'ok': True, 'doc_type': 'cv', 'data': {'personal': {'full_name': 'Layla'}}, 'content': '', 'tokens': 1, 'error': None}
        with mock.patch('apps.cv_builder.views.resumes.services.extract_document', return_value=extracted):
            r = self.client.post(reverse('cv_builder:upload_cv'), {'cv_file': good})
        self.assertIn('/review/', r['Location'])
        scan = fitz.open(); scan.new_page()
        r = self.client.post(reverse('cv_builder:upload_cv'), {'cv_file': SimpleUploadedFile('scan.pdf', scan.tobytes(), content_type='application/pdf')})
        self.assertIn('/start/', r['Location'])
        self.assertEqual(balance(self.user), 1000 - get_service_cost('intake_doc'))   # the scan cost nothing
        from apps.cv_builder.models import SourceDocument
        for d in SourceDocument.objects.all():
            d.purge_file()

    def test_resume_translation_uses_its_own_key_and_refunds_on_failure(self):
        from apps.cv_builder.models import PersonalInfo, Resume
        resume = Resume.objects.create(user=self.user, title='CV')
        PersonalInfo.objects.create(resume=resume, full_name='A')
        url = reverse('cv_builder:translate_resume', args=[resume.pk])
        with mock.patch('apps.cv_builder.views.resumes.services.translate_resume_content',
                        return_value={'ok': False, 'error': 'x', 'content': '', 'tokens': 0}):
            self.client.post(url, {'language': 'ar'})
        self.assertEqual(balance(self.user), 1000)
        from .models import PointsTransaction
        self.assertFalse(PointsTransaction.objects.filter(user=self.user, service_key='translate').exists())
        self.assertTrue(PointsTransaction.objects.filter(user=self.user, service_key='translate_resume').exists())


class SignupGiftTests(TestCase):
    """New accounts get exactly the configured welcome gift (PointsConfig.new_user_gift) – no hidden extra credit."""

    def test_registration_grants_only_the_configured_gift(self):
        from .models import PointsConfig, PointsTransaction
        cfg = PointsConfig.get()
        cfg.new_user_gift = 50
        cfg.save()
        r = self.client.post(reverse('accounts:register'), {
            'email': 'newbie@example.com', 'password': PW, 'confirm_password': PW, 'password_confirm': PW, 'password2': PW, 'accept_terms': 'on', 'country': 'GB',
        })
        user = User.objects.filter(email='newbie@example.com').first()
        self.assertIsNotNone(user, r.content[:300])
        self.assertEqual(balance(user), 50)
        self.assertEqual(list(PointsTransaction.objects.filter(user=user).values_list('action', 'delta')), [('gift', 50)])


class PeakPricingTests(TestCase):
    def test_peak_windows_are_utc_weekdays_only(self):
        from datetime import datetime, timezone as tz
        from .usage import is_peak
        self.assertTrue(is_peak(datetime(2026, 10, 21, 7, 0, tzinfo=tz.utc)))      # Wednesday 07:00
        self.assertFalse(is_peak(datetime(2026, 10, 21, 12, 0, tzinfo=tz.utc)))
        self.assertFalse(is_peak(datetime(2026, 10, 24, 7, 0, tzinfo=tz.utc)))     # Saturday

    def test_recorded_cost_doubles_at_peak(self):
        from decimal import Decimal
        from .usage import compute_cost
        with mock.patch('apps.credits.usage.is_peak', return_value=False):
            off = compute_cost('deepseek-flash', 1000, 1000)
        with mock.patch('apps.credits.usage.is_peak', return_value=True):
            on = compute_cost('deepseek-flash', 1000, 1000)
        self.assertEqual(on, off * 2)
        self.assertEqual(off, Decimal('0.000750'))

    def test_thinking_is_disabled_in_requests(self):
        from . import llm
        self.assertEqual(llm._thinking(), {'thinking': {'type': 'disabled'}})


class LLMErrorTranslationTests(TestCase):
    @override_settings(DEEPSEEK_API_KEY='')
    def test_errors_are_shown_in_the_interface_language_with_a_stable_code(self):
        from django.utils import translation
        from . import llm
        with translation.override('ar'):
            res = llm.chat('s', 'u')
        self.assertEqual(res['code'], 'config')
        self.assertNotIn('not configured', res['error'])          # Arabic text, not the English msgid


class ResetCreditsTests(TestCase):
    def test_dry_run_changes_nothing_and_apply_resets_balances_and_rebuilds_history(self):
        from io import StringIO
        from django.core.management import call_command
        from .models import PointsTransaction
        a, b = make_user('ra'), make_user('rb')
        UserCredits.objects.filter(user=a).update(balance=5792)
        UserCredits.objects.filter(user=b).update(balance=0)
        PointsTransaction.objects.create(user=a, delta=-30, action='ai_service', service_key='summary')
        before = PointsTransaction.objects.count()
        call_command('reset_credits', stdout=StringIO())
        self.assertEqual(PointsTransaction.objects.count(), before)
        self.assertEqual(balance(a), 5792)
        call_command('reset_credits', '--apply', stdout=StringIO())
        self.assertEqual((balance(a), balance(b)), (1000, 1000))
        for user in (a, b):
            rows = PointsTransaction.objects.filter(user=user)
            self.assertEqual([r.delta for r in rows], [1000])                # history adds up to the balance
            self.assertEqual(sum(r.delta for r in rows), balance(user))

    def test_new_users_get_one_dollar(self):
        from .models import PointsConfig
        self.assertEqual(PointsConfig.get().new_user_gift, 1000)
        fresh = User.objects.create_user(username='fresh', email='fresh@example.com', password=PW)
        self.assertEqual(balance(fresh), 1000)


class AdminUsdTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username='boss', email='boss@example.com', password=PW)
        self.client.force_login(self.admin)
        self.user = make_user('target', balance=0)

    def _post(self, name, body):
        return self.client.post(reverse(name), json.dumps(body), content_type='application/json')

    def test_top_up_in_dollars(self):
        r = self._post('credits:admin_add_points', {'user_ids': [self.user.pk], 'amount_usd': '1.5'})
        self.assertTrue(r.json()['ok'], r.content)
        self.assertEqual(balance(self.user), 1500)
        self._post('credits:admin_add_points', {'user_ids': [self.user.pk], 'amount_usd': '-0.25'})
        self.assertEqual(balance(self.user), 1250)
        self.assertEqual(self._post('credits:admin_add_points', {'user_ids': [self.user.pk], 'amount_usd': 'abc'}).status_code, 400)

    def test_service_price_in_dollars_respects_the_floor(self):
        ServiceCost.ensure_defaults()
        ok = self._post('credits:admin_update_service_cost', {'service_key': 'headline', 'cost_usd': '0.25'}).json()
        self.assertEqual((ok['ok'], ok['cost'], ok['cost_display']), (True, 250, '$0.25'))
        low = self._post('credits:admin_update_service_cost', {'service_key': 'intake_voice', 'cost_usd': '0.01'})
        self.assertEqual(low.status_code, 400)
        self.assertIn('$', low.json()['error'])

    def test_welcome_balance_in_dollars(self):
        self.assertTrue(self._post('credits:admin_update_config', {'new_user_gift_usd': '2'}).json()['ok'])
        from .models import PointsConfig
        self.assertEqual(PointsConfig.get().new_user_gift, 2000)

    def test_admin_pages_show_dollars_not_points(self):
        page = self.client.get(reverse('credits:admin_credits')).content.decode()
        self.assertIn('$', page)
        self.assertNotIn('pts / $1', page)
        self.assertEqual(self.client.get(reverse('core:admin_users_points')).status_code, 200)
        self.assertEqual(self.client.get(reverse('core:admin_dashboard')).status_code, 200)

    def test_usd_helpers(self):
        from .templatetags.credits_tags import usd_plain
        from .utils import format_usd, usd_to_points
        self.assertEqual([usd_to_points(x) for x in ('1', '0.1', '1.5', '-0.25', '0.0005')], [1000, 100, 1500, -250, 1])
        self.assertEqual([usd_plain(x) for x in (200, 1500, 15, 1000)], ['0.2', '1.5', '0.015', '1.0'])
        self.assertEqual(format_usd(100), '$0.1')


class ContactPageTests(TestCase):
    def test_public_contact_page_has_email_and_whatsapp_and_the_footer_hides_the_developer(self):
        r = self.client.get('/contact/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('mailto:enjazplatform@joviasat.co.uk', html)
        self.assertIn('https://wa.me/249110100110', html)
        self.assertNotIn('enjaztechnology.com"', html.split('mailto:')[0])   # the developer is named in the footer only


class LegalPagesTests(TestCase):
    def test_public_legal_pages_exist_in_both_languages_and_describe_real_behaviour(self):
        for url, needle_en, needle_ar in (
            ('/terms/', 'prepaid balance in US dollars', 'رصيد مدفوع مسبقاً بالدولار'),
            ('/privacy/', 'AI service provider', '7 أيام'),
            ('/refund-policy/', 'stays in your account until you use it', 'يبقى في حسابك إلى أن تستخدمه'),
        ):
            self.client.cookies['django_language'] = 'en'
            en = self.client.get(url)
            self.assertEqual(en.status_code, 200, url)
            self.assertContains(en, needle_en)
            self.client.cookies['django_language'] = 'ar'
            ar = self.client.get(url)
            self.assertContains(ar, needle_ar)

    def test_legal_pages_identify_jovia_sat_ltd_as_the_provider(self):
        for url in ('/terms/', '/privacy/'):
            for lang in ('en', 'ar'):
                with self.subTest(url=url, lang=lang):
                    self.client.cookies['django_language'] = lang
                    page = self.client.get(url)
                    self.assertContains(page, 'JOVIA SAT LTD')
                    self.assertContains(page, '16705381')                   # Companies House number
                    self.assertContains(page, 'Ruislip, London HA4 7AE' if lang == 'en' else 'رويسليب، لندن HA4 7AE')   # registered office
                    self.assertContains(page, 'mailto:enjazplatform@joviasat.co.uk')
        self.client.cookies['django_language'] = 'en'
        self.assertContains(self.client.get('/terms/'), 'laws of England and Wales')
        self.assertContains(self.client.get('/privacy/'), 'ico.org.uk')
        self.assertContains(self.client.get('/refund-policy/'), 'within <strong>14 days</strong>')

    def test_the_navbar_links_to_every_legal_page_and_the_footer_is_one_credit_line(self):
        html = self.client.get('/contact/').content.decode()
        footer = html[html.index('<footer'):html.index('</footer>')]
        self.assertIn('Developed by <a class="enjaz-name" href="https://enjaztechnology.com"', footer)
        self.assertIn('<strong>ENJAZ</strong>', footer)
        self.assertIn('Managed and operated by', footer)
        self.assertIn('data-partner="jovia"', footer)
        self.assertIn('JOVIA SAT', footer)
        self.assertEqual(footer.count('href='), 1)   # ENJAZ links to its site; the operator opens its card
        self.client.cookies['django_language'] = 'ar'
        self.assertContains(self.client.get('/contact/'), 'جوفيا سات')
        nav = html[html.index('id="appNavbar"'):html.index('</nav>')]
        for url in ('/terms/', '/privacy/', '/refund-policy/', '/contact/'):
            self.assertIn(f'href="{url}"', nav)


class NavbarTests(TestCase):
    def test_navbar_has_contact_and_legal_links(self):
        html = self.client.get('/contact/').content.decode()
        nav = html[html.index('id="appNavbar"'):html.index('</nav>')]
        for url in ('/contact/', '/terms/', '/privacy/', '/refund-policy/', '/about/'):
            self.assertIn(f'href="{url}"', nav)

    def test_admin_pages_use_a_full_width_navbar(self):
        admin = User.objects.create_superuser(username='boss2', email='b2@example.com', password=PW)
        self.client.force_login(admin)
        for name in ('core:admin_dashboard', 'core:admin_users_points', 'credits:admin_credits'):
            html = self.client.get(reverse(name)).content.decode()
            nav = html[html.index('id="appNavbar"'):html.index('</nav>')]
            self.assertIn('class="container-fluid"', nav, name)
        html = self.client.get('/contact/').content.decode()
        self.assertIn('class="container"', html[html.index('id="appNavbar"'):html.index('</nav>')])


class SummarizerLanguageTests(TestCase):
    def setUp(self):
        self.user = make_user('sum', balance=5000)
        self.client.force_login(self.user)

    def _checked(self, lang):
        self.client.cookies['django_language'] = lang
        html = self.client.get(reverse('summarizer:summarize')).content.decode()
        import re
        select = html[html.index('id="outputLang"'):]
        select = select[:select.index('</select>')]
        self.assertEqual(select.count('<option'), 16)                    # every site language
        return re.search(r'<option value="([\w-]+)" selected>', select).group(1)

    def test_output_language_defaults_to_the_interface_language(self):
        self.assertEqual(self._checked('en'), 'en')
        self.assertEqual(self._checked('ar'), 'ar')
        self.assertEqual(self._checked('ja'), 'ja')

    def test_disclaimer_follows_the_interface_not_the_summary_language(self):
        from apps.summarizer.models import Summary
        job = Summary.objects.create(user=self.user, original_filename='a.pdf', original_text='x', summary_text='نص',
                                     output_lang='ar', length='short', status=Summary.STATUS_COMPLETE)
        self.client.cookies['django_language'] = 'en'
        html = self.client.get(reverse('summarizer:result', args=[job.pk])).content.decode()
        self.assertIn('This summary was generated by', html)
        self.assertNotIn('هذا الملخص تم توليده', html)


class SummarizerHeadingsTests(TestCase):
    """The summary is asked in its own language; its length decides its shape."""

    def _call(self, lang, length='medium', premium=None):
        from enjaz_docai import source
        from apps.summarizer import services
        with mock.patch('apps.credits.claude.chat', return_value={'ok': True, 'content': 'x', 'error': None}) as chat:
            if premium is None:
                services.summarize_document(source.from_text('some text ' * 10), length, lang)
            else:
                services.summarize_with_claude(source.from_text('some text ' * 10), length, lang, premium=premium)
        return chat.call_args

    def test_the_summary_follows_its_language_and_length(self):
        self.assertEqual(self._call('ar').args[1], 'Summarise this document in Arabic.')
        self.assertIn('3 to 5', self._call('en', 'short').args[0])
        self.assertIn('for each part or section', self._call('en', 'detailed').args[0])
        self.assertIn('Plain text only', self._call('en').args[0])
        self.assertIn('Markdown', self._call('en', premium=False).args[0])
        premium = self._call('en', premium=True)
        self.assertIn('Be precise', premium.args[0])
        self.assertEqual(premium.kwargs['effort'], 'high')


class OutputLanguageTests(TestCase):
    """The AI services write in any site language, not only Arabic and English."""

    def setUp(self):
        self.user = make_user('ml', balance=20000)
        self.client.force_login(self.user)

    def test_language_registry(self):
        from apps.core import languages
        self.assertEqual(languages.english_name('zh-hans'), 'Simplified Chinese')
        self.assertEqual(languages.english_name('am'), 'Amharic')
        self.assertEqual([c for c in ('ar', 'fa', 'fr', 'ja', 'xx') if languages.is_rtl(c)], ['ar', 'fa'])
        self.assertEqual((languages.supported('de'), languages.supported('xx'), languages.supported('xx', 'ar')), ('de', 'en', 'ar'))
        self.assertEqual(languages.text_in('de', 'Enjaz Platform'), 'Enjaz-Plattform')

    def test_translator_takes_any_pair_of_site_languages(self):
        from apps.translator.models import Translation
        url = reverse('translator:translate')
        r = self.client.post(url, {'document': docx_upload('hello world ' * 20), 'source_lang': 'fr', 'target_lang': 'zh-hans'}).json()
        self.assertTrue(r['ok'], r)
        self.assertEqual(Translation.objects.values_list('source_lang', 'target_lang').get(), ('fr', 'zh-hans'))
        for src, tgt in (('fr', 'fr'), ('xx', 'en')):
            r = self.client.post(url, {'document': docx_upload('hello world ' * 20), 'source_lang': src, 'target_lang': tgt}).json()
            self.assertFalse(r['ok'])

    def test_translator_form_offers_every_language_and_targets_the_interface_language(self):
        self.client.cookies['django_language'] = 'tr'
        html = self.client.get(reverse('translator:translate')).content.decode()
        target = html[html.index('id="targetLang"'):]
        target = target[:target.index('</select>')]
        self.assertEqual(target.count('<option'), 16)
        self.assertIn('<option value="tr" selected>', target)
        self.assertIn('<option value="en" selected>', html[html.index('id="sourceLang"'):html.index('id="targetLang"')])

    def test_translation_prompts_name_the_languages_and_their_direction(self):
        from apps.translator import services
        from enjaz_docai import source
        with mock.patch('apps.credits.claude.chat', return_value={'ok': True, 'content': 'x', 'error': None}) as chat:
            services.translate_document(source.from_text('Hello there.'), 'en', 'fa')
        self.assertEqual(chat.call_args.args[1], 'Translate this document from English into Persian.')
        self.assertIn('Persian, which reads right-to-left', services._premium_system('en', 'fa', 210, 297))
        self.assertIn('Japanese, which reads left-to-right', services._premium_system('ar', 'ja', 210, 297))

    def test_summary_prompt_and_documents_follow_the_summary_language(self):
        from apps.summarizer import services
        from apps.summarizer.models import Summary
        from enjaz_docai import source
        with mock.patch('apps.credits.claude.chat', return_value={'ok': True, 'content': 'x', 'error': None}) as chat:
            services.summarize_document(source.from_text('some text ' * 10), 'medium', 'de')
        self.assertEqual(chat.call_args.args[1], 'Summarise this document in German.')
        job = Summary.objects.create(user=self.user, original_filename='a.pdf', original_text='x', summary_text='## Punkte',
                                     output_lang='fa', length='short', status=Summary.STATUS_COMPLETE)
        design = services.premium_design(job)
        self.assertEqual(design['dir'], 'rtl')
        self.assertIn('پلتفرم Enjaz', design['html'])
        self.assertNotIn('منصة إنجاز', design['html'])
        r = self.client.post(reverse('summarizer:summarize'), {'input_type': 'paste', 'paste_text': 'word ' * 60,
                                                               'length': 'short', 'output_lang': 'ko'}).json()
        self.assertEqual(Summary.objects.get(pk=r['pk']).output_lang, 'ko')

    def test_report_pdfs_print_their_fixed_text_in_the_output_language(self):
        from django.template.loader import render_to_string
        html = render_to_string('comparator/pdf.html', {'lang': 'de', 'dir': 'ltr', 'title': 't', 'date': 'd', 'content': ''})
        self.assertIn('Enjaz-Plattform', html)
        self.assertIn('Erstellt von der <strong>Enjaz-Plattform</strong>', html)
        html = render_to_string('cv_analyzer/pdf.html', {'lang': 'ar', 'dir': 'rtl', 'title': 't', 'date': 'd', 'content': ''})
        self.assertIn('منصة إنجاز — تحليل السيرة الذاتية', html)

    def test_comparisons_and_cv_analysis_write_in_the_interface_language(self):
        from apps.car_comparator import services as car_services
        from apps.comparator.models import Comparison
        self.client.cookies['django_language'] = 'fr'
        r = self.client.post(reverse('comparator:compare'), {'device_a': 'Pixel 9', 'device_b': 'iPhone 16'}).json()
        self.assertEqual(Comparison.objects.get(pk=r['pk']).output_lang, 'fr')
        r = self.client.post(reverse('comparator:compare'), {'device_a': 'Pixel 9', 'device_b': 'iPhone 16', 'output_lang': 'ja'}).json()
        self.assertEqual(Comparison.objects.get(pk=r['pk']).output_lang, 'ja')          # the picker wins over the interface
        for name in ('comparator:compare', 'car_comparator:compare', 'cv_analyzer:analyze'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('<option value="fr" selected>', html[html.index('id="outputLang"'):])
        with mock.patch('apps.credits.llm.chat', return_value={'ok': True, 'content': 'x', 'error': None}) as chat:
            car_services.compare_cars('Camry', 'Accord', 'hi')
        self.assertIn('Write the full comparison in Hindi, including the section headers', chat.call_args.args[0])
        with mock.patch('apps.credits.llm.chat', return_value={'ok': True, 'content': 'x', 'error': None}) as chat:
            car_services.compare_cars('Camry', 'Accord', 'en')
        self.assertIn('Write the full comparison in English.\n', chat.call_args.args[0])

    def test_result_pages_set_the_output_direction(self):
        from apps.comparator.models import Comparison
        job = Comparison.objects.create(user=self.user, device_a='a', device_b='b', output_lang='fa',
                                        result_text='## x', status=Comparison.STATUS_COMPLETE)
        html = self.client.get(reverse('comparator:result', args=[job.pk])).content.decode()
        self.assertIn('direction:rtl;text-align:start', html)
        self.assertIn('فارسی', html)


class ComparisonPageTests(TestCase):
    def setUp(self):
        self.user = make_user('cmp', balance=20000)
        self.client.force_login(self.user)

    def test_results_show_no_pictures(self):
        from apps.car_comparator.models import CarComparison
        from apps.comparator.models import Comparison
        phone = Comparison.objects.create(user=self.user, device_a='Honor 600', device_b='iPhone 17 Pro Max',
                                          output_lang='en', result_text='## x', status=Comparison.STATUS_COMPLETE)
        car = CarComparison.objects.create(user=self.user, car_a='Camry 2024', car_b='Accord 2024',
                                           output_lang='en', result_text='## x', status=CarComparison.STATUS_COMPLETE)
        for url in (reverse('comparator:result', args=[phone.pk]), reverse('car_comparator:result', args=[car.pk])):
            main = self.client.get(url).content.decode().split('<main', 1)[1].split('</main>', 1)[0]
            self.assertNotIn('<img', main)                            # the site logo sits outside <main>


class TermsAcceptanceTests(TestCase):
    def _signup(self, **extra):
        return self.client.post(reverse('accounts:register'), {'email': 'legal@example.com', 'password': PW, 'password_confirm': PW, 'country': 'GB', **extra})

    def test_signup_requires_accepting_the_terms(self):
        r = self._signup()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email='legal@example.com').exists())
        self.assertContains(r, 'Please accept the Terms of Service')

    def test_signup_with_acceptance_works_and_the_page_links_the_policies(self):
        self.assertEqual(self._signup(accept_terms='on').status_code, 302)
        self.assertTrue(User.objects.filter(email='legal@example.com').exists())
        self.client.logout()
        page = self.client.get(reverse('accounts:register')).content.decode()
        self.assertIn('href="/terms/"', page)
        self.assertIn('href="/privacy/"', page)


class NoProviderNamesInPagesTests(TestCase):
    def test_public_pages_do_not_name_the_ai_provider(self):
        for lang in ('en', 'ar'):
            self.client.cookies['django_language'] = lang
            for url in ('/terms/', '/privacy/', '/refund-policy/', '/contact/'):
                self.assertNotContains(self.client.get(url), 'DeepSeek', msg_prefix=f'{lang} {url}')


class BalanceAndPricingPagesTests(TestCase):
    def setUp(self):
        self.user = make_user('payer')
        self.client.force_login(self.user)

    def test_balance_page_has_balance_and_history_but_no_price_list(self):
        page = self.client.get(reverse('credits:my_credits'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Transaction History')
        self.assertContains(page, reverse('credits:add_funds'))
        html = page.content.decode()
        nav = html[html.index('id="appNavbar"'):html.index('</nav>')]
        content = html[html.index('id="appContent"'):]
        self.assertIn(f'href="{reverse("credits:pricing")}"', nav)          # Pricing lives in the navbar...
        self.assertNotIn(reverse('credits:pricing'), content)              # ...not on the balance page
        self.assertNotContains(page, 'p-nav-item')
        self.assertNotContains(page, 'svc-row')

    def test_pricing_page_lists_every_application_with_prices(self):
        page = self.client.get(reverse('credits:pricing'))
        self.assertEqual(page.status_code, 200)
        for tab in ('cvbuilder', 'contract', 'cvanalyzer', 'summarizer', 'documenttools', 'comparator'):
            self.assertContains(page, f'id="tab-{tab}"')
        self.assertContains(page, 'svc-row')
        self.assertNotContains(page, 'Transaction History')
        content = page.content.decode().split('id="appContent"', 1)[1]
        self.assertNotIn(reverse('credits:my_credits'), content)            # My Balance is reached from the navbar
        self.assertIn(reverse('credits:add_funds'), content)

    def test_pricing_page_needs_sign_in_and_is_translated(self):
        self.client.cookies['django_language'] = 'ar'
        self.assertContains(self.client.get(reverse('credits:pricing')), 'الأسعار')
        self.assertContains(self.client.get(reverse('credits:my_credits')), 'صفحة <strong>الأسعار</strong>')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('credits:pricing')).status_code, 302)


class AdminTopUpAccessTests(TestCase):
    """The dashboard is for superusers, so a superuser without the `is_staff` flag must be able to use its buttons."""

    def _post(self, user_ids, amount='5'):
        return self.client.post(reverse('credits:admin_add_points'), json.dumps({'user_ids': user_ids, 'amount_usd': amount}),
                                content_type='application/json')

    def test_superuser_without_staff_flag_can_top_up(self):
        boss = make_user('boss', balance=0, is_staff=False, is_superuser=True)
        target = make_user('target', balance=0)
        self.client.force_login(boss)
        r = self._post([target.pk])
        self.assertEqual((r.status_code, r.json()['ok']), (200, True))
        self.assertEqual(UserCredits.objects.get(user=target).balance, 5000)

    def test_staff_can_and_everyone_else_gets_a_json_refusal_not_a_login_page(self):
        target = make_user('target2', balance=0)
        self.client.force_login(make_user('staffer', balance=0, is_staff=True))
        self.assertTrue(self._post([target.pk]).json()['ok'])
        self.client.force_login(make_user('plain', balance=0))
        r = self._post([target.pk])
        self.assertEqual((r.status_code, r['Content-Type']), (403, 'application/json'))
        self.assertEqual(UserCredits.objects.get(user=target).balance, 5000)            # unchanged by the refused call
        self.client.logout()
        self.assertEqual(self._post([target.pk]).status_code, 302)                       # the site-wide login middleware answers first

    def test_dashboard_page_for_a_superuser_without_staff_flag(self):
        self.client.force_login(make_user('boss2', balance=0, is_staff=False, is_superuser=True))
        self.assertEqual(self.client.get(reverse('credits:admin_credits')).status_code, 200)
