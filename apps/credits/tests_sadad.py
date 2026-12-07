"""SADAD top-ups (riyal accounts): signed request, verified callback/webhook, credited once, never from a forged or wrong message."""
import hashlib
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import sadad
from .models import TopUp, UserCredits
from .utils import get_or_create_credits

User = get_user_model()
KEY = 'testkey123456789'


@override_settings(SADAD_MERCHANT_ID='2975881', SADAD_TEST_KEY=KEY, SADAD_LIVE_KEY='', SADAD_LIVE=False,
                   SADAD_WEBSITE='bananplatform.com', ALLOWED_HOSTS=['*'])
class SadadTests(TestCase):
	def setUp(self):
		self.user = User.objects.create_user('s@example.com', 's@example.com', 'x')
		get_or_create_credits(self.user)
		UserCredits.objects.filter(user=self.user).update(currency='QAR', balance=0)
		self.client.force_login(self.user)

	def _start(self, pack=50):
		return sadad.start(self.user, pack, 'https://bananplatform.com/credits/sadad/callback/')

	def _signed(self, params):
		return {**params, 'checksumhash': sadad.checksum(params)}

	def _callback(self, topup, status='3', amount=None, **extra):
		params = {'MID': '2975881', 'ORDERID': topup.stripe_session_id, 'RESPCODE': '1', 'RESPMSG': 'Txn Success',
		          'STATUS': 'TXN_SUCCESS', 'TXNAMOUNT': amount or f'{topup.amount_cents / 100:.2f}', 'issandboxmode': '1',
		          'transaction_number': 'SD123', 'transaction_status': status, 'website_ref_no': topup.stripe_session_id, **extra}
		return self._signed(params)

	def balance(self):
		return UserCredits.objects.get(user=self.user).balance

	def test_signature_follows_sadads_documented_example(self):
		params = {'CALLBACK_URL': 'https://yoursite.com/callback', 'MOBILE_NO': '97412345678', 'ORDER_ID': 'ORD-20251216-001',
		          'TXN_AMOUNT': '150.00', 'WEBSITE': 'MYSHOP', 'EMAIL': 'user@example.com', 'merchant_id': '123456', 'txnDate': '2025-12-16'}
		ordered = ['CALLBACK_URL', 'EMAIL', 'MOBILE_NO', 'ORDER_ID', 'TXN_AMOUNT', 'WEBSITE', 'merchant_id', 'txnDate']   # PHP ksort
		expected = hashlib.sha256((KEY + ''.join(params[k] for k in ordered)).encode()).hexdigest()
		self.assertEqual(sadad.checksum(params), expected)

	def test_start_signs_the_request_and_keeps_a_pending_riyal_topup(self):
		topup, fields = self._start(50)
		self.assertEqual(topup.status, TopUp.STATUS_PENDING)
		self.assertEqual((topup.provider, topup.currency, topup.amount_cents, topup.points), ('sadad', 'qar', 5000, 50000))
		self.assertEqual(fields['TXN_AMOUNT'], '50.00')
		self.assertEqual(fields['ORDER_ID'], topup.stripe_session_id)
		self.assertEqual(fields['productdetail[0][amount]'], '50.00')
		self.assertTrue(fields['CALLBACK_URL'].startswith('https://'))
		sig = fields.pop('signature')
		signed = {k: v for k, v in fields.items() if not k.startswith('productdetail')}
		self.assertEqual(sig, sadad.checksum(signed))

	def test_unknown_pack_and_dollar_accounts_are_refused(self):
		with self.assertRaises(ValueError):
			self._start(7)
		UserCredits.objects.filter(user=self.user).update(currency='USD')
		with self.assertRaises(ValueError):
			self._start(50)

	def test_verified_success_credits_once_however_often_repeated(self):
		topup, _ = self._start(25)
		data = self._callback(topup)
		resp = self.client.post(reverse('credits:sadad_callback'), data)
		self.assertRedirects(resp, f"{reverse('credits:sadad_result')}?order={topup.stripe_session_id}", fetch_redirect_response=False)
		self.client.post(reverse('credits:sadad_callback'), data)
		webhook = self._signed({'invoiceNumber': '', 'isTestMode': 1, 'merchantId': '2975881', 'message': 'success',
		                        'transactionNumber': 'SD123', 'transactionStatus': 3, 'txnAmount': 25, 'websiteRefNo': topup.stripe_session_id})
		self.client.post(reverse('credits:sadad_webhook'), json.dumps(webhook), content_type='application/json')
		self.assertEqual(self.balance(), 25000)
		topup.refresh_from_db()
		self.assertEqual((topup.status, topup.payment_intent), (TopUp.STATUS_PAID, 'SD123'))

	def test_forged_checksum_credits_nothing(self):
		topup, _ = self._start(25)
		data = self._callback(topup)
		data['checksumhash'] = '0' * 64
		self.client.post(reverse('credits:sadad_callback'), data)
		self.assertEqual(self.balance(), 0)
		self.assertEqual(TopUp.objects.get(pk=topup.pk).status, TopUp.STATUS_PENDING)

	@override_settings(SADAD_MERCHANT_ID='1234567')   # the forgery needs a '3' somewhere after the amount
	def test_our_own_request_signature_cannot_be_replayed_as_a_payment(self):
		"""The checksum joins values without names, so the signed request that passes through the buyer's browser can be
		re-cut into "paid" fields that carry the very same signature."""
		topup, fields = self._start(100)
		sent = {k: v for k, v in fields.items() if k != 'signature' and not k.startswith('productdetail')}
		head, tail = ''.join(sent[k] for k in sorted(sent)).split(topup.stripe_session_id, 1)
		tail = tail[len('100.00'):]
		cut = tail.index('3')
		forged = {'A': head, 'ORDERID': topup.stripe_session_id, 'TXNAMOUNT': '100.00', 'a': tail[:cut],
		          'transaction_status': '3', 'z': tail[cut + 1:], 'checksumhash': fields['signature']}
		self.assertEqual(sadad.checksum({k: v for k, v in forged.items() if k != 'checksumhash'}), fields['signature'])
		self.client.post(reverse('credits:sadad_callback'), forged)
		webhook = {'a': head, 'txnAmount': '100.00', 'websiteRefNo': topup.stripe_session_id, 'checksumhash': fields['signature']}
		self.client.post(reverse('credits:sadad_webhook'), json.dumps(webhook), content_type='application/json')
		self.assertFalse(sadad.verify(forged))
		self.assertEqual(self.balance(), 0)
		self.assertEqual(TopUp.objects.get(pk=topup.pk).status, TopUp.STATUS_PENDING)

	def test_changed_amount_is_not_credited(self):
		topup, _ = self._start(100)
		self.client.post(reverse('credits:sadad_callback'), self._callback(topup, amount='10.00'))
		self.assertEqual(self.balance(), 0)
		self.assertEqual(TopUp.objects.get(pk=topup.pk).status, TopUp.STATUS_FAILED)

	def test_in_progress_waits_and_a_later_webhook_settles_it(self):
		topup, _ = self._start(50)
		self.client.post(reverse('credits:sadad_callback'), self._callback(topup, status='1'))
		self.assertEqual(TopUp.objects.get(pk=topup.pk).status, TopUp.STATUS_PENDING)
		webhook = self._signed({'isTestMode': 1, 'merchantId': '2975881', 'message': 'success', 'transactionNumber': 'SD9',
		                        'transactionStatus': 3, 'txnAmount': 50.0, 'websiteRefNo': topup.stripe_session_id})
		resp = self.client.post(reverse('credits:sadad_webhook'), json.dumps(webhook), content_type='application/json')
		self.assertEqual(resp.json(), {'status': 'success'})
		self.assertEqual(self.balance(), 50000)

	def test_failure_marks_failed_without_credit(self):
		topup, _ = self._start(50)
		self.client.post(reverse('credits:sadad_callback'), self._callback(topup, status='2'))
		self.assertEqual(TopUp.objects.get(pk=topup.pk).status, TopUp.STATUS_FAILED)
		self.assertEqual(self.balance(), 0)

	def test_bad_webhook_still_answers_success(self):
		resp = self.client.post(reverse('credits:sadad_webhook'), 'not json', content_type='application/json')
		self.assertEqual(resp.status_code, 200)
		self.assertEqual(resp.json(), {'status': 'success'})

	@override_settings(SADAD_LIVE=True, SADAD_LIVE_KEY=KEY)
	def test_a_test_mode_payment_never_credits_the_live_site(self):
		topup, _ = self._start(25)
		self.client.post(reverse('credits:sadad_callback'), self._callback(topup))
		self.assertEqual(self.balance(), 0)

	def test_start_view_renders_an_auto_posting_form_to_sadad(self):
		resp = self.client.post(reverse('credits:sadad_start'), {'pack': '25'})
		self.assertContains(resp, 'https://sadadqa.com/webpurchase')
		self.assertNotContains(resp, 'MOBILE_NO')
		self.assertNotContains(resp, KEY)

	def test_result_page_shows_only_the_owners_topup(self):
		topup, _ = self._start(25)
		other = User.objects.create_user('o@example.com', 'o@example.com', 'x')
		self.client.force_login(other)
		resp = self.client.get(reverse('credits:sadad_result'), {'order': topup.stripe_session_id})
		self.assertRedirects(resp, reverse('credits:add_funds'), fetch_redirect_response=False)
