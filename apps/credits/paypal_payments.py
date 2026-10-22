"""
PayPal top-ups (Orders v2), sharing the TopUp model and the money rules of payments.py:
credit only from a PayPal-verified capture, re-check amount/currency/user against our own TopUp row,
credit at most once, and take points back on refunds and reversals (never below zero).
"""
import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import paypal
from .models import PointsTransaction, TopUp
from .payments import POINTS_PER_CENT, TooManyPending, _take_back
from .utils import get_or_create_credits

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return settings.PAYPAL_ENABLED


def _cents(amount: dict) -> int | None:
    try:
        return int((Decimal(str(amount['value'])) * 100).to_integral_exact())
    except (KeyError, TypeError, InvalidOperation):
        return None


def create_checkout(user, pack_usd: int, return_url: str, cancel_url: str) -> str:
    """Create a TopUp and a PayPal order; returns the PayPal approval URL."""
    if pack_usd not in settings.TOPUP_PACKS_USD:
        raise ValueError('unknown pack')
    since = timezone.now() - timedelta(hours=1)
    if TopUp.objects.filter(user=user, status=TopUp.STATUS_PENDING, created_at__gte=since).count() >= settings.TOPUP_MAX_PENDING_PER_HOUR:
        raise TooManyPending()
    cents = pack_usd * 100
    topup = TopUp.objects.create(
        user=user, provider=TopUp.PROVIDER_PAYPAL, stripe_session_id=f'paypal-{uuid.uuid4()}',
        amount_cents=cents, currency=settings.TOPUP_CURRENCY, points=cents * POINTS_PER_CENT,
    )
    try:
        order = paypal.create_order(
            payment_id=topup.pk,
            request_id=topup.stripe_session_id,        # 'paypal-<uuid>': unique across databases
            amount=f'{pack_usd:.2f}',
            currency=settings.TOPUP_CURRENCY.upper(),
            description=f'Enjaz Platform balance - ${pack_usd}',
            return_url=return_url,
            cancel_url=cancel_url,
        )
        topup.paypal_order_id = order['id']
        topup.save(update_fields=['paypal_order_id'])
        return paypal.approval_url(order)
    except Exception:
        topup.status = TopUp.STATUS_FAILED
        topup.note = 'Could not create the PayPal order'
        topup.save(update_fields=['status', 'note'])
        raise


@transaction.atomic
def fulfill_capture(topup_id: int, capture: dict) -> TopUp:
    """Credit the balance for a completed PayPal capture. Safe to call any number of times."""
    topup = TopUp.objects.select_for_update().select_related('user').get(pk=topup_id, provider=TopUp.PROVIDER_PAYPAL)
    if topup.status != TopUp.STATUS_PENDING:
        return topup                                          # already handled (reload / webhook retry)
    if capture.get('status') != 'COMPLETED':
        return topup                                          # e.g. PENDING review: wait for the webhook

    amount = capture.get('amount') or {}
    problems = []
    if _cents(amount) != topup.amount_cents:
        problems.append(f'amount {amount.get("value")} != {topup.amount_cents / 100:.2f}')
    if str(amount.get('currency_code', '')).lower() != topup.currency:
        problems.append(f'currency {amount.get("currency_code")} != {topup.currency}')
    custom_id = capture.get('custom_id')
    if custom_id is not None and str(custom_id) != str(topup.pk):
        problems.append('topup mismatch')
    if problems:
        topup.status = TopUp.STATUS_FAILED
        topup.note = 'NOT CREDITED – ' + '; '.join(problems)
        topup.save(update_fields=['status', 'note'])
        logger.error('PayPal capture for TopUp %s rejected: %s', topup.pk, topup.note)
        return topup

    get_or_create_credits(topup.user).add(
        topup.points, description=f'Top-up ${topup.amount_cents / 100:.2f} (PayPal)',
        action=PointsTransaction.ACTION_RECHARGE)
    topup.status = TopUp.STATUS_PAID
    topup.paid_at = timezone.now()
    topup.paypal_capture_id = capture.get('id') or ''
    topup.save(update_fields=['status', 'paid_at', 'paypal_capture_id'])
    return topup


def _capture_id_from_refund(refund: dict) -> str:
    for link in refund.get('links', []):
        if link.get('rel') == 'up':
            return link['href'].rstrip('/').rsplit('/', 1)[-1]
    return ''


@transaction.atomic
def handle_refund(refund: dict) -> TopUp | None:
    """PAYMENT.CAPTURE.REFUNDED: take back the points for this refund (each refund id applies once)."""
    capture_id = _capture_id_from_refund(refund)
    topup = TopUp.objects.select_for_update().filter(paypal_capture_id=capture_id or '__none__').first()
    refund_id = refund.get('id') or ''
    if topup is None or topup.status in (TopUp.STATUS_PENDING, TopUp.STATUS_FAILED, TopUp.STATUS_EXPIRED):
        return topup
    if not refund_id or refund_id in topup.paypal_refund_ids.split():
        return topup
    delta = _cents(refund.get('amount') or {}) or 0
    if delta > 0:
        refunded = min(topup.refunded_cents + delta, topup.amount_cents)
        removed = _take_back(topup, (refunded - topup.refunded_cents) * POINTS_PER_CENT,
                             f'Refund of ${delta / 100:.2f} (PayPal)')
        topup.points_taken_back += removed
        topup.refunded_cents = refunded
        topup.paypal_refund_ids = f'{topup.paypal_refund_ids} {refund_id}'.strip()
        if topup.status != TopUp.STATUS_DISPUTED:
            topup.status = TopUp.STATUS_REFUNDED if refunded >= topup.amount_cents else TopUp.STATUS_PARTIAL
        topup.save()
    return topup


@transaction.atomic
def handle_reversal(capture: dict) -> TopUp | None:
    """PAYMENT.CAPTURE.REVERSED (chargeback): take the remaining points back at once."""
    topup = TopUp.objects.select_for_update().filter(paypal_capture_id=capture.get('id') or '__none__').first()
    if topup is None or topup.status == TopUp.STATUS_DISPUTED:
        return topup
    removed = _take_back(topup, topup.points - topup.points_taken_back, 'Chargeback (PayPal reversal)')
    topup.points_taken_back += removed
    topup.status = TopUp.STATUS_DISPUTED
    topup.save()
    logger.error('PAYPAL REVERSAL on TopUp %s (user %s): %s points taken back', topup.pk, topup.user_id, removed)
    return topup


def process_event(event: dict) -> str:
    """Dispatch one signature-verified PayPal webhook event. Unknown events are acknowledged and ignored."""
    kind, resource = event.get('event_type'), event.get('resource') or {}
    if kind == 'PAYMENT.CAPTURE.COMPLETED':
        custom_id = str(resource.get('custom_id') or '')
        if custom_id.isdigit() and TopUp.objects.filter(pk=custom_id, provider=TopUp.PROVIDER_PAYPAL).exists():
            fulfill_capture(int(custom_id), resource)
        else:
            logger.error('PayPal capture %s completed but no matching TopUp (custom_id=%r)', resource.get('id'), custom_id)
    elif kind == 'PAYMENT.CAPTURE.REFUNDED':
        handle_refund(resource)
    elif kind == 'PAYMENT.CAPTURE.REVERSED':
        handle_reversal(resource)
    else:
        return 'ignored'
    return 'handled'
