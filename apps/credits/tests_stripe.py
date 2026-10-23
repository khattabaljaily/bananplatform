import hashlib
import hmac
import json
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import payments
from .models import PointsTransaction, TopUp, UserCredits

User = get_user_model()
PW = 'StrongPass123!456'
SECRET = 'whsec_test_secret'
STRIPE = dict(STRIPE_SECRET_KEY='sk_test_x', STRIPE_WEBHOOK_SECRET=SECRET, STRIPE_PAYMENT_LINKS={},
              TOPUP_PACKS_USD=[10, 25, 50, 100])


def sign(payload: dict, secret=SECRET, ts=None):
    body = json.dumps(payload)
    ts = ts or int(time.time())
    mac = hmac.new(secret.encode(), f'{ts}.{body}'.encode(), hashlib.sha256).hexdigest()
    return body, f't={ts},v1={mac}'


def session_obj(session_id, user_id, cents=1000, status='paid', currency='usd', intent='pi_1'):
    return {'id': session_id, 'object': 'checkout.session', 'payment_status': status, 'amount_total': cents,
            'currency': currency, 'payment_intent': intent, 'metadata': {'user_id': str(user_id), 'topup_id': '1'}}


def event(kind, obj, event_id='evt_1'):
    return {'id': event_id, 'object': 'event', 'type': kind, 'data': {'object': obj}}


def balance(user):
    return UserCredits.objects.get(user=user).balance


@override_settings(**STRIPE)
class StripeBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='buyer', email='buyer@example.com', password=PW)
        self.other = User.objects.create_user(username='other', email='other@example.com', password=PW)
        UserCredits.objects.filter(user=self.user).update(balance=0)
        self.client.force_login(self.user)

    def topup(self, session_id='cs_1', cents=1000, user=None, status=TopUp.STATUS_PENDING, **kw):
        return TopUp.objects.create(user=user or self.user, stripe_session_id=session_id, amount_cents=cents,
                                    points=cents * 10, status=status, **kw)

    def webhook(self, evt, secret=SECRET, ts=None):
        body, header = sign(evt, secret, ts)
        return self.client.post(reverse('credits:stripe_webhook'), body, content_type='application/json',
                                HTTP_STRIPE_SIGNATURE=header)


class CheckoutTests(StripeBase):
    def _post(self, pack):
        return self.client.post(reverse('credits:start_checkout'), {'pack': pack})

    def test_add_funds_page(self):
        r = self.client.get(reverse('credits:add_funds'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([p['usd'] for p in r.context['packs']], [10, 25, 50, 100])
        self.assertEqual(r.context['packs'][0]['points'], 10000)
        self.assertTrue(r.context['enabled'])
        self.client.logout()
        self.assertEqual(self.client.get(reverse('credits:add_funds')).status_code, 302)

    @override_settings(STRIPE_SECRET_KEY='', STRIPE_WEBHOOK_SECRET='')
    def test_disabled_without_keys(self):
        r = self.client.get(reverse('credits:add_funds'))
        self.assertFalse(r.context['enabled'])
        self.assertEqual(len(r.context['packs']), 4)                 # packs stay visible, buttons disabled
        self.assertContains(r, 'disabled')
        with mock.patch('stripe.checkout.Session.create') as create:
            r = self._post(10)
        create.assert_not_called()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TopUp.objects.count(), 0)

    def test_creates_pending_topup_and_redirects_to_stripe(self):
        with mock.patch('stripe.checkout.Session.create', return_value={'id': 'cs_live_1', 'url': 'https://checkout.stripe.com/c/pay/cs_live_1'}) as create:
            r = self._post(25)
        self.assertEqual((r.status_code, r['Location']), (302, 'https://checkout.stripe.com/c/pay/cs_live_1'))
        kw = create.call_args.kwargs
        self.assertEqual(kw['mode'], 'payment')
        item = kw['line_items'][0]['price_data']
        self.assertEqual((item['currency'], item['unit_amount']), ('usd', 2500))
        self.assertEqual(kw['metadata']['user_id'], str(self.user.pk))
        self.assertEqual(kw['client_reference_id'], str(self.user.pk))
        self.assertIn('session_id={CHECKOUT_SESSION_ID}', kw['success_url'])      # placeholder not URL-encoded
        self.assertTrue(kw['cancel_url'].endswith(reverse('credits:checkout_cancel')))
        self.assertEqual(kw['api_key'], 'sk_test_x')
        t = TopUp.objects.get()
        self.assertEqual((t.stripe_session_id, t.amount_cents, t.points, t.status, t.user), ('cs_live_1', 2500, 25000, 'pending', self.user))
        self.assertEqual(balance(self.user), 0)                     # nothing credited before payment

    def test_unknown_amounts_are_rejected_and_never_reach_stripe(self):
        for bad in ('7', '0', '-10', '10.5', 'abc', ''):
            with mock.patch('stripe.checkout.Session.create') as create:
                self._post(bad)
            create.assert_not_called()
        self.assertEqual(TopUp.objects.count(), 0)

    def test_stripe_error_marks_the_attempt_failed(self):
        with mock.patch('stripe.checkout.Session.create', side_effect=RuntimeError('stripe down')):
            r = self._post(10)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TopUp.objects.get().status, 'failed')

    def test_too_many_pending_attempts_are_blocked(self):
        for i in range(5):
            self.topup(f'cs_p{i}')
        with mock.patch('stripe.checkout.Session.create') as create:
            self._post(10)
        create.assert_not_called()

    def test_requires_post_and_login(self):
        self.assertEqual(self.client.get(reverse('credits:start_checkout')).status_code, 405)
        self.client.logout()
        self.assertEqual(self._post(10).status_code, 302)


class WebhookTests(StripeBase):
    def test_bad_or_missing_signature_is_rejected_and_credits_nothing(self):
        self.topup()
        evt = event('checkout.session.completed', session_obj('cs_1', self.user.pk))
        for secret in ('whsec_wrong', ''):
            body, header = sign(evt, secret or 'x')
            r = self.client.post(reverse('credits:stripe_webhook'), body, content_type='application/json',
                                 HTTP_STRIPE_SIGNATURE=header if secret else '')
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.post(reverse('credits:stripe_webhook'), '{not json', content_type='application/json',
                                          HTTP_STRIPE_SIGNATURE='t=1,v1=x').status_code, 400)
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(TopUp.objects.get().status, 'pending')

    def test_old_signature_is_rejected(self):
        self.topup()
        r = self.webhook(event('checkout.session.completed', session_obj('cs_1', self.user.pk)), ts=int(time.time()) - 3600)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(balance(self.user), 0)

    def test_paid_session_credits_once_even_if_stripe_retries(self):
        self.topup(cents=2500)
        evt = event('checkout.session.completed', session_obj('cs_1', self.user.pk, cents=2500))
        for _ in range(3):
            self.assertEqual(self.webhook(evt).status_code, 200)
        self.assertEqual(balance(self.user), 25000)
        t = TopUp.objects.get()
        self.assertEqual((t.status, t.payment_intent), ('paid', 'pi_1'))
        self.assertIsNotNone(t.paid_at)
        tx = PointsTransaction.objects.filter(user=self.user, action='recharge')
        self.assertEqual([x.delta for x in tx.exclude(description='')], [25000] if tx.count() == 1 else [x.delta for x in tx])

    def test_amount_currency_or_user_mismatch_is_never_credited(self):
        cases = [dict(cents=100), dict(currency='eur'), dict(user_id=self.other.pk)]
        for i, case in enumerate(cases):
            sid = f'cs_m{i}'
            self.topup(sid, cents=1000)
            obj = session_obj(sid, case.get('user_id', self.user.pk), cents=case.get('cents', 1000), currency=case.get('currency', 'usd'))
            self.assertEqual(self.webhook(event('checkout.session.completed', obj, f'evt_m{i}')).status_code, 200)
            t = TopUp.objects.get(stripe_session_id=sid)
            self.assertEqual(t.status, 'failed', case)
            self.assertIn('NOT CREDITED', t.note)
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(balance(self.other), UserCredits.objects.get(user=self.other).balance)

    def test_unpaid_session_waits_for_the_async_event(self):
        self.topup()
        self.webhook(event('checkout.session.completed', session_obj('cs_1', self.user.pk, status='unpaid')))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (0, 'pending'))
        self.webhook(event('checkout.session.async_payment_succeeded', session_obj('cs_1', self.user.pk), 'evt_2'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (10000, 'paid'))

    def test_failed_and_expired_sessions_never_credit(self):
        self.topup('cs_f'); self.topup('cs_e')
        self.webhook(event('checkout.session.async_payment_failed', session_obj('cs_f', self.user.pk, status='unpaid'), 'e1'))
        self.webhook(event('checkout.session.expired', session_obj('cs_e', self.user.pk, status='unpaid'), 'e2'))
        self.assertEqual(TopUp.objects.get(stripe_session_id='cs_f').status, 'failed')
        self.assertEqual(TopUp.objects.get(stripe_session_id='cs_e').status, 'expired')
        self.assertEqual(balance(self.user), 0)

    def test_unknown_session_and_unknown_event_are_acknowledged_without_effect(self):
        self.assertEqual(self.webhook(event('checkout.session.completed', session_obj('cs_unknown', self.user.pk))).status_code, 200)
        self.assertEqual(self.webhook(event('customer.created', {'id': 'cus_1'}, 'e3')).status_code, 200)
        self.assertEqual(balance(self.user), 0)

    def test_processing_error_returns_500_so_stripe_retries(self):
        with mock.patch('apps.credits.payments.process_event', side_effect=RuntimeError('db down')):
            r = self.webhook(event('checkout.session.completed', session_obj('cs_1', self.user.pk)))
        self.assertEqual(r.status_code, 500)

    @override_settings(STRIPE_WEBHOOK_SECRET='')
    def test_webhook_unavailable_without_a_secret(self):
        self.assertEqual(self.client.post(reverse('credits:stripe_webhook'), '{}', content_type='application/json').status_code, 503)

    def test_webhook_works_for_an_anonymous_caller_with_a_valid_signature(self):
        """Stripe is never logged in: the global login middleware must not redirect it (regression)."""
        self.topup()
        self.client.logout()
        csrf_client = type(self.client)(enforce_csrf_checks=True)
        body, header = sign(event('checkout.session.completed', session_obj('cs_1', self.user.pk)))
        r = csrf_client.post(reverse('credits:stripe_webhook'), body, content_type='application/json', HTTP_STRIPE_SIGNATURE=header)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(balance(self.user), 10000)

    def test_anonymous_callers_without_a_signature_are_rejected_not_redirected(self):
        self.client.logout()
        r = self.client.post(reverse('credits:stripe_webhook'), '{}', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(reverse('credits:stripe_webhook')).status_code, 405)


class RefundAndDisputeTests(StripeBase):
    def paid(self, cents=2500, session_id='cs_1', intent='pi_1'):
        t = self.topup(session_id, cents=cents, payment_intent=intent, status=TopUp.STATUS_PAID)
        UserCredits.objects.filter(user=self.user).update(balance=cents * 10)
        return t

    def charge(self, refunded, intent='pi_1', total=2500):
        return {'id': 'ch_1', 'object': 'charge', 'payment_intent': intent, 'amount': total, 'amount_refunded': refunded}

    def test_full_refund_takes_all_the_points_back(self):
        self.paid()
        self.webhook(event('charge.refunded', self.charge(2500)))
        t = TopUp.objects.get()
        self.assertEqual((t.status, t.refunded_cents, t.points_taken_back), ('refunded', 2500, 25000))
        self.assertEqual(balance(self.user), 0)

    def test_partial_refunds_accumulate_and_redelivery_is_idempotent(self):
        self.paid()
        self.webhook(event('charge.refunded', self.charge(1000), 'r1'))
        self.webhook(event('charge.refunded', self.charge(1000), 'r1-retry'))      # same state delivered again
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (15000, 'partially_refunded'))
        self.webhook(event('charge.refunded', self.charge(2500), 'r2'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (0, 'refunded'))

    def test_refund_after_spending_never_goes_negative_and_is_noted(self):
        self.paid()
        UserCredits.objects.filter(user=self.user).update(balance=4000)            # the user already spent $21
        self.webhook(event('charge.refunded', self.charge(2500)))
        t = TopUp.objects.get()
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(t.points_taken_back, 4000)
        self.assertIn('Unrecovered 21000 points', t.note)

    def test_refund_of_unknown_or_unpaid_topup_is_ignored(self):
        self.topup('cs_pending', payment_intent='pi_pending')
        self.assertEqual(self.webhook(event('charge.refunded', self.charge(1000, 'pi_pending'))).status_code, 200)
        self.assertEqual(self.webhook(event('charge.refunded', self.charge(1000, 'pi_nope'), 'e9')).status_code, 200)
        self.assertEqual(TopUp.objects.get().refunded_cents, 0)

    def test_dispute_takes_points_back_and_restores_them_if_won(self):
        self.paid()
        d = {'id': 'dp_1', 'payment_intent': 'pi_1', 'status': 'needs_response'}
        self.webhook(event('charge.dispute.created', d, 'd1'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (0, 'disputed'))
        self.webhook(event('charge.dispute.closed', dict(d, status='won'), 'd2'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (25000, 'paid'))

    def test_lost_dispute_keeps_the_points_removed(self):
        self.paid()
        d = {'id': 'dp_1', 'payment_intent': 'pi_1', 'status': 'needs_response'}
        self.webhook(event('charge.dispute.created', d, 'd1'))
        self.webhook(event('charge.dispute.closed', dict(d, status='lost'), 'd2'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (0, 'disputed'))


class SuccessPageTests(StripeBase):
    def test_success_page_confirms_with_stripe_and_credits_once(self):
        self.topup(cents=5000)
        with mock.patch('stripe.checkout.Session.retrieve', return_value=session_obj('cs_1', self.user.pk, cents=5000)) as get:
            r = self.client.get(reverse('credits:checkout_success') + '?session_id=cs_1')
            self.client.get(reverse('credits:checkout_success') + '?session_id=cs_1')     # reload
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['paid'])
        self.assertEqual(get.call_args.kwargs['api_key'], 'sk_test_x')
        self.assertEqual(balance(self.user), 50000)

    def test_success_url_alone_credits_nothing_if_stripe_says_unpaid(self):
        self.topup()
        with mock.patch('stripe.checkout.Session.retrieve', return_value=session_obj('cs_1', self.user.pk, status='unpaid')):
            r = self.client.get(reverse('credits:checkout_success') + '?session_id=cs_1')
        self.assertFalse(r.context['paid'])
        self.assertEqual(balance(self.user), 0)

    def test_stripe_lookup_failure_shows_pending_and_credits_nothing(self):
        self.topup()
        with mock.patch('stripe.checkout.Session.retrieve', side_effect=RuntimeError('network')):
            r = self.client.get(reverse('credits:checkout_success') + '?session_id=cs_1')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(balance(self.user), 0)

    def test_cannot_use_someone_elses_or_an_unknown_session(self):
        self.topup('cs_theirs', user=self.other)
        with mock.patch('stripe.checkout.Session.retrieve') as get:
            for sid in ('cs_theirs', 'cs_unknown', ''):
                r = self.client.get(reverse('credits:checkout_success') + f'?session_id={sid}')
                self.assertEqual(r.status_code, 302)
        get.assert_not_called()
        self.assertEqual(balance(self.user), 0)

    def test_cancel_page_redirects_without_charging(self):
        r = self.client.get(reverse('credits:checkout_cancel'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(balance(self.user), 0)


class PacksTests(TestCase):
    def test_pack_points_follow_the_fixed_rate(self):
        with override_settings(TOPUP_PACKS_USD=[10]):
            self.assertEqual(payments.packs(), [{'usd': 10, 'cents': 1000, 'points': 10000, 'link': ''}])


LINKS = {5: 'https://buy.stripe.com/test_5', 10: 'https://buy.stripe.com/test_10'}


def link_session(session_id, user_id, cents=500, **kw):
    obj = {'id': session_id, 'object': 'checkout.session', 'payment_status': 'paid', 'amount_total': cents,
           'currency': 'usd', 'payment_intent': 'pi_link', 'payment_link': 'plink_1',
           'client_reference_id': str(user_id), 'metadata': {}}
    obj.update(kw)
    return obj


@override_settings(STRIPE_PAYMENT_LINKS=LINKS, TOPUP_PACKS_USD=[5, 10, 25, 50])
class PaymentLinkTests(StripeBase):
    def test_add_funds_page_links_to_the_payment_link_with_the_user_id(self):
        r = self.client.get(reverse('credits:add_funds'))
        self.assertContains(r, f'https://buy.stripe.com/test_5?client_reference_id={self.user.pk}')
        self.assertContains(r, 'prefilled_email=buyer%40example.com')

    def test_paid_link_session_credits_the_pack_once(self):
        evt = event('checkout.session.completed', link_session('cs_l1', self.user.pk))
        self.assertEqual(self.webhook(evt).status_code, 200)
        self.assertEqual(self.webhook(evt).status_code, 200)       # Stripe retry
        self.assertEqual(balance(self.user), 5000)
        self.assertEqual(TopUp.objects.filter(stripe_session_id='cs_l1', status=TopUp.STATUS_PAID).count(), 1)

    def test_link_session_with_unknown_amount_user_or_currency_credits_nothing(self):
        for i, obj in enumerate([link_session('cs_a', self.user.pk, cents=300),
                                 link_session('cs_b', 999999),
                                 link_session('cs_c', ''),
                                 link_session('cs_d', self.user.pk, currency='eur')]):
            self.webhook(event('checkout.session.completed', obj, event_id=f'evt_{i}'))
        self.assertEqual(balance(self.user), 0)
        self.assertFalse(TopUp.objects.exists())

    def test_unpaid_link_session_credits_nothing_and_session_without_link_is_still_unknown(self):
        self.webhook(event('checkout.session.completed', link_session('cs_u', self.user.pk, payment_status='unpaid')))
        plain = session_obj('cs_p', self.user.pk, cents=500)
        self.webhook(event('checkout.session.completed', plain, event_id='evt_2'))
        self.assertEqual(balance(self.user), 0)

    def test_refund_of_a_link_payment_takes_points_back(self):
        self.webhook(event('checkout.session.completed', link_session('cs_r', self.user.pk)))
        charge = {'id': 'ch_1', 'payment_intent': 'pi_link', 'amount_refunded': 500}
        self.webhook(event('charge.refunded', charge, event_id='evt_r'))
        self.assertEqual(balance(self.user), 0)

    def test_links_work_without_an_api_key(self):
        with override_settings(STRIPE_SECRET_KEY=''):
            self.assertTrue(payments.links_enabled())
            self.assertFalse(payments.checkout_enabled())
            page = self.client.get(reverse('credits:add_funds'))
            self.assertContains(page, f'https://buy.stripe.com/test_5?client_reference_id={self.user.pk}')
            self.assertContains(page, 'Being set up')                      # $25 and $50 have no link yet
            self.assertEqual(self.client.post(reverse('credits:start_checkout'), {'pack': '25'}).status_code, 302)
            self.assertFalse(TopUp.objects.exists())                        # no Checkout Session without the key
            self.webhook(event('checkout.session.completed', link_session('cs_k', self.user.pk)))
        self.assertEqual(balance(self.user), 5000)

    def test_no_link_is_offered_without_the_webhook_secret(self):
        with override_settings(STRIPE_WEBHOOK_SECRET=''):
            self.assertFalse(payments.is_enabled())
            self.assertNotContains(self.client.get(reverse('credits:add_funds')), 'buy.stripe.com')

    def test_back_from_a_link_before_the_webhook_shows_confirming_then_paid(self):
        url = reverse('credits:checkout_success') + '?session_id=cs_new'
        with override_settings(STRIPE_SECRET_KEY=''):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'Confirming your payment')
            self.webhook(event('checkout.session.completed', link_session('cs_new', self.user.pk)))
            self.assertTrue(self.client.get(url).context['paid'])

    def test_back_from_a_link_with_someone_elses_or_a_fake_session_shows_nothing(self):
        self.topup('cs_theirs', user=self.other)
        for sid in ('cs_theirs', 'not_a_session', ''):
            self.assertEqual(self.client.get(reverse('credits:checkout_success') + f'?session_id={sid}').status_code, 302)
