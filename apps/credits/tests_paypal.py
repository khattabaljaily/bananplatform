import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import paypal
from .models import PointsTransaction, TopUp, UserCredits

User = get_user_model()
PW = 'StrongPass123!456'
PAYPAL = dict(PAYPAL_ENABLED=True, PAYPAL_WEBHOOK_ID='WH1', TOPUP_PACKS_USD=[10, 25, 50, 100])


def capture(value='10.00', status='COMPLETED', capture_id='CAP1', currency='USD', custom_id=None):
    cap = {'id': capture_id, 'status': status, 'amount': {'currency_code': currency, 'value': value}}
    if custom_id is not None:
        cap['custom_id'] = str(custom_id)
    return cap


def order_result(**kw):
    return {'purchase_units': [{'payments': {'captures': [capture(**kw)]}}]}


def balance(user):
    return UserCredits.objects.get(user=user).balance


@override_settings(**PAYPAL)
class PayPalTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='buyer', email='buyer@example.com', password=PW)
        self.other = User.objects.create_user(username='other', email='other@example.com', password=PW)
        UserCredits.objects.filter(user=self.user).update(balance=0)
        self.client.force_login(self.user)

    def start(self, pack='10'):
        order = {'id': 'ORDER1', 'links': [{'rel': 'payer-action', 'href': 'https://paypal.test/approve'}]}
        with mock.patch.object(paypal, 'create_order', return_value=order) as create:
            resp = self.client.post(reverse('credits:paypal_start'), {'pack': pack})
        return resp, create

    def ret(self, result, token='ORDER1'):
        with mock.patch.object(paypal, 'capture_order', return_value=result):
            return self.client.get(reverse('credits:paypal_return'), {'token': token})

    def webhook(self, evt, verified=True):
        with mock.patch.object(paypal, 'verify_webhook', return_value=verified):
            return self.client.post(reverse('credits:paypal_webhook'), json.dumps(evt), content_type='application/json')

    def test_start_creates_pending_topup_and_redirects_to_paypal(self):
        resp, create = self.start()
        self.assertRedirects(resp, 'https://paypal.test/approve', fetch_redirect_response=False)
        topup = TopUp.objects.get()
        self.assertEqual((topup.provider, topup.paypal_order_id, topup.status, topup.amount_cents, topup.points),
                         ('paypal', 'ORDER1', 'pending', 1000, 10000))
        self.assertEqual(create.call_args.kwargs['amount'], '10.00')
        self.assertEqual(create.call_args.kwargs['currency'], 'USD')
        self.assertTrue(create.call_args.kwargs['request_id'].startswith('paypal-'))   # UUID-based idempotency key

    def test_start_rejects_unknown_pack(self):
        self.start(pack='7')
        self.assertFalse(TopUp.objects.exists())

    def test_start_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.post(reverse('credits:paypal_start'), {'pack': '10'}).status_code, 302)
        self.assertFalse(TopUp.objects.exists())

    def test_failed_order_creation_marks_topup_failed(self):
        with mock.patch.object(paypal, 'create_order', side_effect=paypal.PayPalError('boom')):
            self.client.post(reverse('credits:paypal_start'), {'pack': '10'})
        self.assertEqual(TopUp.objects.get().status, 'failed')

    def test_return_credits_once(self):
        self.start()
        self.ret(order_result())
        self.ret(order_result())
        self.assertEqual(balance(self.user), 10000)
        self.assertEqual(PointsTransaction.objects.filter(user=self.user, action='recharge').count(), 1)
        topup = TopUp.objects.get()
        self.assertEqual((topup.status, topup.paypal_capture_id), ('paid', 'CAP1'))

    def test_return_rejects_amount_mismatch(self):
        self.start()
        self.ret(order_result(value='1.00'))
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(TopUp.objects.get().status, 'failed')

    def test_return_rejects_currency_mismatch(self):
        self.start()
        self.ret(order_result(currency='EUR'))
        self.assertEqual(balance(self.user), 0)

    def test_pending_capture_waits_for_webhook(self):
        self.start()
        self.ret(order_result(status='PENDING'))
        self.assertEqual((balance(self.user), TopUp.objects.get().status), (0, 'pending'))

    def test_return_ignores_other_users_order(self):
        self.start()
        self.client.force_login(self.other)
        with mock.patch.object(paypal, 'capture_order') as cap:
            self.client.get(reverse('credits:paypal_return'), {'token': 'ORDER1'})
        cap.assert_not_called()
        self.assertEqual(balance(self.user), 0)

    def test_cancel_closes_pending_topup(self):
        self.start()
        self.client.get(reverse('credits:paypal_cancel'), {'token': 'ORDER1'})
        self.assertEqual(TopUp.objects.get().status, 'expired')

    def completed_event(self, topup, **kw):
        return {'event_type': 'PAYMENT.CAPTURE.COMPLETED', 'resource': capture(custom_id=topup.pk, **kw)}

    def test_webhook_credits_and_is_idempotent_with_return(self):
        self.start()
        topup = TopUp.objects.get()
        self.assertEqual(self.webhook(self.completed_event(topup)).status_code, 200)
        self.webhook(self.completed_event(topup))
        self.ret(order_result())
        self.assertEqual(balance(self.user), 10000)

    def test_webhook_rejects_bad_signature(self):
        self.start()
        topup = TopUp.objects.get()
        self.assertEqual(self.webhook(self.completed_event(topup), verified=False).status_code, 400)
        self.assertEqual(balance(self.user), 0)

    @override_settings(PAYPAL_WEBHOOK_ID='')
    def test_webhook_disabled_without_webhook_id(self):
        self.assertEqual(self.webhook({'event_type': 'x'}).status_code, 503)

    def paid_topup(self):
        self.start()
        self.ret(order_result())
        return TopUp.objects.get()

    def refund_event(self, refund_id, value):
        return {'event_type': 'PAYMENT.CAPTURE.REFUNDED', 'resource': {
            'id': refund_id, 'amount': {'currency_code': 'USD', 'value': value},
            'links': [{'rel': 'up', 'href': 'https://api-m.paypal.com/v2/payments/captures/CAP1'}]}}

    def test_partial_then_full_refund_takes_points_back_once_each(self):
        self.paid_topup()
        self.webhook(self.refund_event('R1', '4.00'))
        self.webhook(self.refund_event('R1', '4.00'))      # redelivery
        self.assertEqual(balance(self.user), 6000)
        self.assertEqual(TopUp.objects.get().status, 'partially_refunded')
        self.webhook(self.refund_event('R2', '6.00'))
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(TopUp.objects.get().status, 'refunded')

    def test_refund_never_takes_balance_below_zero(self):
        topup = self.paid_topup()
        UserCredits.objects.filter(user=self.user).update(balance=2500)   # user already spent 7500
        self.webhook(self.refund_event('R1', '10.00'))
        self.assertEqual(balance(self.user), 0)
        topup.refresh_from_db()
        self.assertIn('Unrecovered', topup.note)

    def test_reversal_takes_remaining_points_back(self):
        self.paid_topup()
        self.webhook({'event_type': 'PAYMENT.CAPTURE.REVERSED', 'resource': {'id': 'CAP1'}})
        self.assertEqual(balance(self.user), 0)
        self.assertEqual(TopUp.objects.get().status, 'disputed')


@override_settings(**PAYPAL)
class PayPalClientTests(TestCase):
    def test_capture_sends_a_json_body(self):
        """PayPal rejects a body-less capture with 415 UNSUPPORTED_MEDIA_TYPE."""
        resp = mock.Mock(ok=True, content=b'{}')
        resp.json.return_value = {}
        with mock.patch.object(paypal, 'get_access_token', return_value='tok'), \
                mock.patch.object(paypal.requests, 'request', return_value=resp) as req:
            paypal.capture_order('ORDER1')
        self.assertEqual(req.call_args.kwargs['json'], {})
        self.assertEqual(req.call_args.kwargs['headers']['PayPal-Request-Id'], 'capture-ORDER1')


@override_settings(**PAYPAL)
class PayPalWebhookAnonymousTests(TestCase):
    """PayPal is never logged in: the login middleware must let the webhook through to the signature check."""

    def post(self):
        return self.client.post(reverse('credits:paypal_webhook'), '{}', content_type='application/json')

    def test_anonymous_post_reaches_the_view_and_is_rejected_by_signature(self):
        with mock.patch.object(paypal, 'verify_webhook', return_value=False):
            self.assertEqual(self.post().status_code, 400)        # not a 302 to the login page

    def test_anonymous_signed_post_is_processed(self):
        with mock.patch.object(paypal, 'verify_webhook', return_value=True):
            self.assertEqual(self.post().status_code, 200)
