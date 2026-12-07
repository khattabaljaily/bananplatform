"""
SADAD (Qatar) top-ups in riyals: Web Checkout 2.1 (https://developer.sadad.qa/web-checkout_2.1/).

Flow: we create a TopUp and post a signed form to SADAD's hosted page; SADAD posts the result back to the customer's
browser (callback, form-encoded) and to our server (webhook, JSON). Both carry a checksumhash we verify with the secret key.
There is no status API: a payment left "in progress" (1) is settled by a later webhook (SADAD reconciles after midnight).

Money rules (do not weaken), as for Stripe:
  * The balance is credited ONLY from a SADAD message whose checksum verifies, with transaction status 3 (successful).
  * Order, amount and test/live mode are re-checked against our own TopUp row before crediting.
  * Crediting is idempotent: a TopUp leaves "pending" once, however many times SADAD repeats (or someone replays) a message.
"""
import hashlib
import hmac
import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts import operators
from .models import PointsTransaction, TopUp
from .utils import get_or_create_credits

logger = logging.getLogger(__name__)

CHECKOUT_URL = 'https://sadadqa.com/webpurchase'          # one endpoint: the key decides test or live
QATAR = ZoneInfo('Asia/Qatar')
STATUS_IN_PROGRESS, STATUS_FAILED, STATUS_SUCCESS = 1, 2, 3


def secret_key() -> str:
    return settings.SADAD_LIVE_KEY if settings.SADAD_LIVE else settings.SADAD_TEST_KEY


def is_enabled() -> bool:
    return bool(settings.SADAD_MERCHANT_ID and secret_key())


def allowed(user) -> bool:
    """SADAD sells riyals: only an account kept in riyals (the Gulf edition) is credited from it."""
    return get_or_create_credits(user).currency == 'QAR'


def _text(value) -> str:
    """A value as SADAD (PHP) concatenates it: 5 → "5", 5.0 → "5", None → ""."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return '1' if value else ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def checksum(params: dict, key: str | None = None) -> str:
    """SHA-256 of the secret key followed by the values sorted by key name (byte order, as PHP ksort), lowercase hex."""
    data = (key if key is not None else secret_key()) + ''.join(_text(params[k]) for k in sorted(params))
    return hashlib.sha256(data.encode()).hexdigest()


def verify(params: dict) -> bool:
    """A callback or webhook is SADAD's when its checksumhash matches the other fields."""
    received = str(params.get('checksumhash') or '')
    if not received or not secret_key():
        return False
    rest = {k: v for k, v in params.items() if k != 'checksumhash'}
    # The checksum joins the values with neither names nor separators, so the signature of a checkout REQUEST (ours, or
    # another system's on the same merchant key), which every buyer sees, also "verifies" the same text re-cut into any
    # field names. Such a text always holds the request's CALLBACK_URL; a genuine SADAD result holds no address.
    if '://' in ''.join(_text(rest[k]) for k in sorted(rest)):
        return False
    return hmac.compare_digest(checksum(rest).lower(), received.lower())


class TooManyPending(Exception):
    pass


def start(user, pack_qar: int, callback_url: str, ip_country: str = '') -> tuple[TopUp, dict]:
    """Create a TopUp and the signed fields to post to SADAD. Raises ValueError for an unknown pack or account."""
    if pack_qar not in settings.GULF_TOPUP_PACKS_QAR or not allowed(user):
        raise ValueError('unknown pack')
    since = timezone.now() - timedelta(hours=1)
    if TopUp.objects.filter(user=user, status=TopUp.STATUS_PENDING, created_at__gte=since).count() >= settings.TOPUP_MAX_PENDING_PER_HOUR:
        raise TooManyPending()
    if not callback_url.startswith('https://'):
        callback_url = 'https://' + callback_url.split('://', 1)[-1]   # SADAD refuses a plain-http CALLBACK_URL
    order_id = f'BP{uuid.uuid4().hex[:20].upper()}'
    topup = TopUp.objects.create(
        user=user, provider=TopUp.PROVIDER_SADAD, stripe_session_id=order_id, amount_cents=pack_qar * 100, currency='qar',
        points=pack_qar * 1000, operator=operators.of_user(user).key, ip_country=ip_country,
        note='SADAD test mode' if not settings.SADAD_LIVE else '',
    )
    fields = {
        'merchant_id': settings.SADAD_MERCHANT_ID,
        'ORDER_ID': order_id,
        'WEBSITE': settings.SADAD_WEBSITE,
        'TXN_AMOUNT': f'{pack_qar}.00',
        'CUST_ID': user.email or str(user.pk),
        'EMAIL': user.email,
        'CALLBACK_URL': callback_url,
        'txnDate': timezone.now().astimezone(QATAR).strftime('%Y-%m-%d %H:%M:%S'),
    }
    # Lowercase hex: SADAD's sandbox rejects the uppercase form its signature page shows (its Python sample is lowercase).
    fields['signature'] = checksum(fields)
    # One product line for the whole pack: without it SADAD answers "Amount must be greater than 1". Not signed.
    fields.update({'productdetail[0][order_id]': order_id, 'productdetail[0][amount]': fields['TXN_AMOUNT'],
                   'productdetail[0][quantity]': '1'})
    return topup, fields


@transaction.atomic
def apply_result(order_id: str, status, amount, sandbox, transaction_number: str, source: str) -> TopUp | None:
    """Act on a VERIFIED callback or webhook. Safe to call any number of times; returns the TopUp or None if unknown."""
    topup = TopUp.objects.select_for_update().filter(provider=TopUp.PROVIDER_SADAD, stripe_session_id=order_id or '__none__').first()
    if topup is None:
        logger.error('SADAD %s for unknown order %r (transaction %s)', source, order_id, transaction_number)
        return None
    if topup.status != TopUp.STATUS_PENDING:
        return topup                                              # already settled: a repeat or a replay
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = 0
    if status == STATUS_IN_PROGRESS or status not in (STATUS_FAILED, STATUS_SUCCESS):
        return topup                                              # wait for the final word
    if transaction_number:
        topup.payment_intent = transaction_number
    if status == STATUS_FAILED:
        topup.status = TopUp.STATUS_FAILED
        topup.note = (topup.note + f'\nFailed ({source})').strip()
        topup.save(update_fields=['status', 'note', 'payment_intent'])
        return topup

    problems = []
    try:
        paid = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        paid = None
    if paid != Decimal(topup.amount_cents) / 100:
        problems.append(f'amount {amount!r} != {topup.amount_cents / 100:.2f}')
    if str(_text(sandbox)) == '1' and settings.SADAD_LIVE:
        problems.append('a test-mode payment reached the live site')
    if problems:
        topup.status = TopUp.STATUS_FAILED
        topup.note = (topup.note + '\nNOT CREDITED – ' + '; '.join(problems)).strip()
        topup.save(update_fields=['status', 'note', 'payment_intent'])
        logger.error('SADAD order %s rejected: %s', order_id, topup.note)
        return topup

    get_or_create_credits(topup.user).add(topup.points, description=f'Top-up {topup.amount_cents // 100} QAR (SADAD)',
                                          action=PointsTransaction.ACTION_RECHARGE)
    topup.status = TopUp.STATUS_PAID
    topup.paid_at = timezone.now()
    topup.save(update_fields=['status', 'paid_at', 'payment_intent'])
    return topup


def handle_callback(post: dict) -> TopUp | None:
    """The form SADAD posts through the customer's browser. Returns the TopUp, or None when unverified or unknown."""
    if not verify(post):
        logger.error('SADAD callback with a bad checksum for order %r', post.get('ORDERID'))
        return None
    status = post.get('transaction_status') or {'TXN_SUCCESS': 3, 'TXN_FAILURE': 2}.get(post.get('STATUS', ''), 1)
    return apply_result(post.get('ORDERID') or post.get('website_ref_no'), status, post.get('TXNAMOUNT'),
                        post.get('issandboxmode'), post.get('transaction_number', ''), 'callback')


def handle_webhook(payload: dict) -> TopUp | None:
    """SADAD's server-to-server JSON notice."""
    if not isinstance(payload, dict) or not verify(payload):
        logger.error('SADAD webhook with a bad checksum for order %r', payload.get('websiteRefNo') if isinstance(payload, dict) else None)
        return None
    return apply_result(payload.get('websiteRefNo'), payload.get('transactionStatus'), payload.get('txnAmount'),
                        payload.get('isTestMode'), str(payload.get('transactionNumber') or ''), 'webhook')
