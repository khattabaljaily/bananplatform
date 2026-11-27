"""
Stripe top-ups.

Money rules (do not weaken):
  * The balance is credited ONLY from a Stripe-verified paid Checkout Session (webhook, or the success page
    re-reading the session from Stripe) – never from anything the browser sends.
  * Amount, currency and user are re-checked against our own TopUp row before crediting.
  * Crediting is idempotent: a TopUp is paid once, however many times Stripe retries or the user reloads.
  * Refunds and disputes take the corresponding points back (never below zero).
"""
import logging
import uuid
from datetime import timedelta
from urllib.parse import urlencode

import stripe
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.accounts import operators
from .models import PointsTransaction, TopUp, UserCredits
from .utils import get_or_create_credits

logger = logging.getLogger(__name__)

POINTS_PER_CENT = 10          # 1 point = $0.001 → 1 cent = 10 points


def checkout_enabled() -> bool:
    """Checkout Sessions we create ourselves: need the API key, and the webhook secret to confirm payment."""
    return bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET)


def links_enabled() -> bool:
    """Payment Links need no API key: the signed webhook alone confirms the payment and credits the balance."""
    return bool(settings.STRIPE_WEBHOOK_SECRET and settings.STRIPE_PAYMENT_LINKS)


def is_enabled() -> bool:
    return checkout_enabled() or links_enabled()


def payment_link_url(user, pack_usd: int) -> str:
    """The Stripe Payment Link for a pack with the user's id attached (client_reference_id), or '' if none is set.
    Without the webhook secret we could not confirm the payment, so no link is offered."""
    base = settings.STRIPE_PAYMENT_LINKS.get(pack_usd, '')
    if not base or not settings.STRIPE_WEBHOOK_SECRET:
        return ''
    query = {'client_reference_id': str(user.pk)}
    if user.email:
        query['prefilled_email'] = user.email
    return f'{base}{"&" if "?" in base else "?"}{urlencode(query)}'


def packs(user=None) -> list[dict]:
    return [{'usd': usd, 'cents': usd * 100, 'points': usd * 100 * POINTS_PER_CENT,
             'link': payment_link_url(user, usd) if user is not None else ''}
            for usd in settings.TOPUP_PACKS_USD]


def gulf_packs() -> list[dict]:
    """The Gulf edition's top-up amounts in whole riyals (the balance counts thousandths). Paid through SADAD (not built yet)."""
    return [{'qar': qar, 'points': qar * 1000} for qar in settings.GULF_TOPUP_PACKS_QAR]


def stripe_allowed(user) -> bool:
    """Stripe sells dollars; an account kept in riyals (the Gulf edition) must never be credited from a Stripe payment,
    whatever link or session is used."""
    return get_or_create_credits(user).currency == 'USD'


class TooManyPending(Exception):
    pass


def create_checkout(user, pack_usd: int, success_url: str, cancel_url: str) -> str:
    """Create a TopUp and a Stripe Checkout Session; returns the hosted payment page URL."""
    if pack_usd not in settings.TOPUP_PACKS_USD or not stripe_allowed(user):
        raise ValueError('unknown pack')
    since = timezone.now() - timedelta(hours=1)
    if TopUp.objects.filter(user=user, status=TopUp.STATUS_PENDING, created_at__gte=since).count() >= settings.TOPUP_MAX_PENDING_PER_HOUR:
        raise TooManyPending()
    cents = pack_usd * 100
    topup = TopUp.objects.create(
        user=user, stripe_session_id=f'pending-{uuid.uuid4()}', amount_cents=cents,
        currency=settings.TOPUP_CURRENCY, points=cents * POINTS_PER_CENT, operator=operators.of_user(user).key,
    )
    params = dict(
        mode='payment',
        client_reference_id=str(user.pk),
        customer_email=user.email or None,
        line_items=[{
            'quantity': 1,
            'price_data': {
                'currency': settings.TOPUP_CURRENCY,
                'unit_amount': cents,
                'product_data': {'name': f'Enjaz Platform balance – ${pack_usd}'},
            },
        }],
        metadata={'topup_id': str(topup.pk), 'user_id': str(user.pk)},
        payment_intent_data={'metadata': {'topup_id': str(topup.pk), 'user_id': str(user.pk)},
                             'description': f'Balance top-up ${pack_usd} (user {user.pk})'},
        success_url=success_url,
        cancel_url=cancel_url,
    )
    if settings.STRIPE_AUTOMATIC_TAX:
        params['automatic_tax'] = {'enabled': True}
    try:
        session = stripe.checkout.Session.create(api_key=settings.STRIPE_SECRET_KEY, **params)
    except Exception:
        topup.status = TopUp.STATUS_FAILED
        topup.note = 'Could not create the Stripe session'
        topup.save(update_fields=['status', 'note'])
        raise
    topup.stripe_session_id = session['id']
    topup.save(update_fields=['stripe_session_id'])
    return session['url']


def _get(obj, key, default=None):
    try:
        return obj[key]
    except (KeyError, TypeError):
        return default


def _topup_from_payment_link(session) -> TopUp | None:
    """
    A session that came from a Stripe Payment Link has no TopUp row yet. Create one only when the user (from
    client_reference_id) exists and the amount/currency is exactly one of our packs; otherwise credit nothing.
    """
    if not _get(session, 'payment_link'):
        return None
    User = get_user_model()
    ref = str(_get(session, 'client_reference_id') or '')
    user = User.objects.filter(pk=ref).first() if ref.isdigit() else None
    cents = _get(session, 'amount_total')
    if user is not None and not stripe_allowed(user):
        logger.error('Payment Link session %s not credited: user %s is served in riyals, not dollars', session['id'], ref)
        return None
    if user is None or str(_get(session, 'currency', '')).lower() != settings.TOPUP_CURRENCY \
            or cents not in [usd * 100 for usd in settings.TOPUP_PACKS_USD]:
        logger.error('Payment Link session %s not credited: user=%r amount=%r currency=%r',
                     session['id'], ref, cents, _get(session, 'currency'))
        return None
    topup, _created = TopUp.objects.get_or_create(
        stripe_session_id=session['id'],
        defaults=dict(user=user, amount_cents=cents, currency=settings.TOPUP_CURRENCY,
                      points=cents * POINTS_PER_CENT, note='Payment Link', operator=operators.of_user(user).key))
    return topup


@transaction.atomic
def fulfill_session(session) -> TopUp | None:
    """
    Credit the balance for a paid Checkout Session. Safe to call any number of times.
    Returns the TopUp, or None when the session is unknown to us.
    """
    session_id = session['id']
    topup = TopUp.objects.select_for_update().filter(stripe_session_id=session_id).first()
    if topup is None and _get(session, 'payment_status') == 'paid':
        if _topup_from_payment_link(session) is not None:
            topup = TopUp.objects.select_for_update().get(stripe_session_id=session_id)
    if topup is None:
        logger.error('Stripe session %s paid but no TopUp row exists – investigate manually', session_id)
        return None
    if topup.status != TopUp.STATUS_PENDING:
        return topup                                          # already handled (retry / reload)
    if _get(session, 'payment_status') != 'paid':
        return topup                                          # e.g. delayed payment method: wait for the async event
    metadata = _get(session, 'metadata') or {}
    problems = []
    if _get(session, 'amount_total') != topup.amount_cents:
        problems.append(f'amount {_get(session, "amount_total")} != {topup.amount_cents}')
    if str(_get(session, 'currency', '')).lower() != topup.currency:
        problems.append(f'currency {_get(session, "currency")} != {topup.currency}')
    buyer = _get(metadata, 'user_id') or _get(session, 'client_reference_id') or ''
    if str(buyer) != str(topup.user_id):
        problems.append('user mismatch')
    if problems:
        topup.status = TopUp.STATUS_FAILED
        topup.note = 'NOT CREDITED – ' + '; '.join(problems)
        topup.save(update_fields=['status', 'note'])
        logger.error('Stripe session %s rejected: %s', session_id, topup.note)
        return topup

    credits = get_or_create_credits(topup.user)
    credits.add(topup.points, description=f'Top-up ${topup.amount_cents / 100:.2f} (card)', action=PointsTransaction.ACTION_RECHARGE)
    topup.status = TopUp.STATUS_PAID
    topup.paid_at = timezone.now()
    topup.payment_intent = _get(session, 'payment_intent') or ''
    topup.save(update_fields=['status', 'paid_at', 'payment_intent'])
    return topup


def _take_back(topup: TopUp, points: int, reason: str) -> int:
    """Remove up to `points` from the user's balance (never below zero). Returns what was actually removed."""
    if points <= 0:
        return 0
    credits = get_or_create_credits(topup.user)
    credits.refresh_from_db(fields=['balance'])
    removed = min(points, max(credits.balance, 0))
    if removed:
        UserCredits.objects.filter(pk=credits.pk).update(balance=Greatest(F('balance') - removed, 0))
        PointsTransaction.objects.create(user=topup.user, delta=-removed, action=PointsTransaction.ACTION_REFUND, description=reason)
    shortfall = points - removed
    if shortfall:
        topup.note = (topup.note + f'\nUnrecovered {shortfall} points ({reason}) – the user had already spent them.').strip()
    return removed


@transaction.atomic
def handle_refund(charge) -> TopUp | None:
    """charge.refunded: remove the points that correspond to the newly refunded amount."""
    topup = TopUp.objects.select_for_update().filter(payment_intent=_get(charge, 'payment_intent') or '__none__').first()
    if topup is None or topup.status in (TopUp.STATUS_PENDING, TopUp.STATUS_FAILED, TopUp.STATUS_EXPIRED):
        return topup
    refunded = int(_get(charge, 'amount_refunded', 0) or 0)
    delta = refunded - topup.refunded_cents
    if delta > 0:
        removed = _take_back(topup, delta * POINTS_PER_CENT, f'Refund of ${delta / 100:.2f} (Stripe)')
        topup.points_taken_back += removed
        topup.refunded_cents = refunded
        topup.status = TopUp.STATUS_REFUNDED if refunded >= topup.amount_cents else TopUp.STATUS_PARTIAL
        topup.save()
    return topup


@transaction.atomic
def handle_dispute_created(dispute) -> TopUp | None:
    """A chargeback: take the remaining points back at once; they are restored if the dispute is won."""
    topup = TopUp.objects.select_for_update().filter(payment_intent=_get(dispute, 'payment_intent') or '__none__').first()
    if topup is None:
        return None
    remaining = topup.points - topup.points_taken_back
    removed = _take_back(topup, remaining, 'Chargeback (Stripe dispute)')
    topup.points_taken_back += removed
    topup.status = TopUp.STATUS_DISPUTED
    topup.save()
    logger.error('STRIPE DISPUTE on TopUp %s (user %s): %s points taken back', topup.pk, topup.user_id, removed)
    return topup


@transaction.atomic
def handle_dispute_closed(dispute) -> TopUp | None:
    topup = TopUp.objects.select_for_update().filter(payment_intent=_get(dispute, 'payment_intent') or '__none__').first()
    if topup is None or topup.status != TopUp.STATUS_DISPUTED:
        return topup
    if _get(dispute, 'status') == 'won' and topup.points_taken_back:
        get_or_create_credits(topup.user).add(topup.points_taken_back, description='Dispute won – points restored', action=PointsTransaction.ACTION_REFUND)
        topup.points_taken_back = 0
        topup.status = TopUp.STATUS_PAID
    topup.save()
    return topup


def mark_closed(session, status: str, note: str) -> TopUp | None:
    with transaction.atomic():
        topup = TopUp.objects.select_for_update().filter(stripe_session_id=session['id']).first()
        if topup and topup.status == TopUp.STATUS_PENDING:
            topup.status, topup.note = status, note
            topup.save(update_fields=['status', 'note'])
        return topup


def process_event(event) -> str:
    """Dispatch one verified Stripe event. Unknown events are acknowledged and ignored."""
    kind, obj = event['type'], event['data']['object']
    if kind in ('checkout.session.completed', 'checkout.session.async_payment_succeeded'):
        fulfill_session(obj)
    elif kind == 'checkout.session.async_payment_failed':
        mark_closed(obj, TopUp.STATUS_FAILED, 'Payment failed')
    elif kind == 'checkout.session.expired':
        mark_closed(obj, TopUp.STATUS_EXPIRED, 'Checkout expired')
    elif kind == 'charge.refunded':
        handle_refund(obj)
    elif kind == 'charge.dispute.created':
        handle_dispute_created(obj)
    elif kind == 'charge.dispute.closed':
        handle_dispute_closed(obj)
    else:
        return 'ignored'
    return 'handled'
