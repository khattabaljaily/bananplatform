import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import guards
from .charging import InsufficientCredits, charged
from .models import AIUsage, PointsTransaction, ServiceCost, UserCredits
from .utils import check_and_deduct

User = get_user_model()
PW = 'StrongPass123!456'


def make_user(name, balance=1000, **kw):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password=PW, **kw)
    UserCredits.objects.filter(user=user).update(balance=balance)
    return user


def usage(user=None, cost='0.001', ago=timedelta(0), n=1):
    for _ in range(n):
        row = AIUsage.objects.create(user=user, service_key='x', model='m', cost_usd=Decimal(cost))
        AIUsage.objects.filter(pk=row.pk).update(created_at=timezone.now() - ago)


def balance(user):
    return UserCredits.objects.get(user=user).balance


class GuardBase(TestCase):
    def setUp(self):
        guards.reset_cache()
        self.user = make_user('g1')
        ServiceCost.objects.update_or_create(service_key='summary', defaults={'service_name': 's', 'base_cost': 10})
        self.addCleanup(guards.reset_cache)


class MonthlyBudgetTests(GuardBase):
    @override_settings(AI_MONTHLY_BUDGET_USD=0.01)
    def test_budget_reached_refuses_new_work_without_charging(self):
        usage(cost='0.02')
        guards.reset_cache()
        r = check_and_deduct(self.user, 'summary')
        self.assertEqual((r['ok'], r['error_code']), (False, 'budget_exhausted'))
        self.assertEqual(balance(self.user), 1000)

    @override_settings(AI_MONTHLY_BUDGET_USD=0.01)
    def test_budget_not_reached_allows_work(self):
        usage(cost='0.005')
        guards.reset_cache()
        self.assertTrue(check_and_deduct(self.user, 'summary')['ok'])

    @override_settings(AI_MONTHLY_BUDGET_USD=0.01)
    def test_last_months_spend_does_not_count(self):
        usage(cost='5', ago=timedelta(days=40))
        guards.reset_cache()
        self.assertTrue(check_and_deduct(self.user, 'summary')['ok'])

    @override_settings(AI_MONTHLY_BUDGET_USD=0.01)
    def test_admins_are_exempt(self):
        root = make_user('root', is_superuser=True)
        usage(cost='9')
        guards.reset_cache()
        self.assertTrue(check_and_deduct(root, 'summary')['ok'])

    def test_spend_total_is_cached_for_a_minute_and_can_be_refreshed(self):
        usage(cost='0.5')
        self.assertEqual(guards.spend_this_month_usd(force=True), Decimal('0.5'))
        usage(cost='0.5')
        self.assertEqual(guards.spend_this_month_usd(), Decimal('0.5'))           # cached
        self.assertEqual(guards.spend_this_month_usd(force=True), Decimal('1.0'))

    @override_settings(AI_MONTHLY_BUDGET_USD=0.01)
    def test_every_entry_point_reports_it_with_a_503_and_a_friendly_message(self):
        usage(cost='0.02')
        guards.reset_cache()
        self.client.force_login(self.user)
        # CV builder AI endpoint
        from apps.cv_builder.models import Resume
        resume = Resume.objects.create(user=self.user, title='CV')
        with mock.patch('apps.cv_builder.views.ai.services.generate_headline') as gen:
            r = self.client.post(reverse('cv_builder:ai_generate_headline'), json.dumps({'resume_id': resume.pk, 'job_title': 'x'}),
                                 content_type='application/json')
        gen.assert_not_called()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()['error_code'], 'budget_exhausted')
        self.assertIn('temporarily unavailable', r.json()['error'])
        # a two-step app
        r = self.client.post(reverse('summarizer:summarize'), {'input_type': 'paste', 'paste_text': 'word ' * 60, 'length': 'short', 'output_lang': 'en'})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(balance(self.user), 1000)


class PerUserLimitTests(GuardBase):
    @override_settings(AI_MAX_CALLS_PER_HOUR=3)
    def test_hourly_call_limit_blocks_only_that_user(self):
        usage(self.user, n=3)
        r = check_and_deduct(self.user, 'summary')
        self.assertEqual((r['ok'], r['error_code']), (False, 'rate_limited'))
        self.assertTrue(check_and_deduct(make_user('g2'), 'summary')['ok'])

    @override_settings(AI_MAX_CALLS_PER_HOUR=3)
    def test_calls_older_than_an_hour_do_not_count(self):
        usage(self.user, n=3, ago=timedelta(hours=2))
        self.assertTrue(check_and_deduct(self.user, 'summary')['ok'])

    @override_settings(AI_MAX_REFUNDS_PER_DAY=2)
    def test_daily_refund_limit(self):
        for _ in range(2):
            PointsTransaction.objects.create(user=self.user, delta=5, action='refund')
        self.assertEqual(check_and_deduct(self.user, 'summary')['error_code'], 'rate_limited')
        PointsTransaction.objects.filter(user=self.user).update(created_at=timezone.now() - timedelta(days=2))
        self.assertTrue(check_and_deduct(self.user, 'summary')['ok'])

    @override_settings(AI_MAX_CALLS_PER_HOUR=1)
    def test_rate_limit_gives_429_in_apps_and_a_clear_message(self):
        usage(self.user)
        self.client.force_login(self.user)
        r = self.client.post(reverse('comparator:compare'), {'device_a': 'iPhone 15', 'device_b': 'Galaxy S24'})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()['error_code'], 'rate_limited')
        self.assertEqual(balance(self.user), 1000)

    @override_settings(AI_MAX_CALLS_PER_HOUR=1)
    def test_charged_context_carries_the_reason(self):
        usage(self.user)
        with self.assertRaises(InsufficientCredits) as cm:
            with charged(self.user, 'summary'):
                self.fail('must not run')
        self.assertEqual(cm.exception.code, 'rate_limited')

    def test_insufficient_balance_still_reports_402(self):
        UserCredits.objects.filter(user=self.user).update(balance=0)
        self.client.force_login(self.user)
        r = self.client.post(reverse('comparator:compare'), {'device_a': 'iPhone 15', 'device_b': 'Galaxy S24'})
        self.assertEqual((r.status_code, r.json()['error_code']), (402, 'insufficient_credits'))


class FailClosedTests(GuardBase):
    def test_a_broken_credits_system_never_gives_free_ai(self):
        from apps.cv_builder.models import Resume
        resume = Resume.objects.create(user=self.user, title='CV')
        self.client.force_login(self.user)
        with mock.patch('apps.credits.utils.check_and_deduct', side_effect=RuntimeError('db hiccup')), \
             mock.patch('apps.cv_builder.views.ai.services.generate_headline') as gen:
            r = self.client.post(reverse('cv_builder:ai_generate_headline'), json.dumps({'resume_id': resume.pk, 'job_title': 'x'}),
                                 content_type='application/json')
        gen.assert_not_called()
        self.assertEqual(r.status_code, 503)


class CpuRateLimitTests(GuardBase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        from apps.cv_builder.models import Resume, ResumeTemplate
        from apps.cv_builder.views.helpers import _ensure_default_resume_templates
        _ensure_default_resume_templates()
        self.resume = Resume.objects.create(user=self.user, title='CV')
        self.template = ResumeTemplate.objects.get(slug='smart')
        self.client.force_login(self.user)

    def test_allowed_counts_per_user_and_scope(self):
        from apps.cv_builder import ratelimit
        other = make_user('g3')
        self.assertEqual([ratelimit.allowed(self.user, 's', 3) for _ in range(5)], [True, True, True, False, False])
        self.assertTrue(ratelimit.allowed(other, 's', 3))                      # another user
        self.assertTrue(ratelimit.allowed(self.user, 'other-scope', 3))        # another scope

    def test_pdf_export_fit_and_live_preview_return_429_when_over_the_limit(self):
        with mock.patch('apps.cv_builder.ratelimit.allowed', return_value=False):
            r = self.client.get(reverse('cv_builder:export_pdf_with_template', args=[self.resume.pk, self.template.pk]))
            self.assertEqual(r.status_code, 429)
            r = self.client.post(reverse('cv_builder:design_fit', args=[self.resume.pk]))
            self.assertEqual(r.status_code, 429)
            r = self.client.post(reverse('cv_builder:preview_live', args=[self.resume.pk]), {'section': 'personal', 'full_name': 'x'})
            self.assertEqual(r.status_code, 429)

    def test_normal_use_is_not_limited(self):
        r = self.client.get(reverse('cv_builder:export_pdf_with_template', args=[self.resume.pk, self.template.pk]))
        self.assertEqual(r.status_code, 200)
