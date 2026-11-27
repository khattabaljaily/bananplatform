import logging

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import payments
from .models import TopUp
from .utils import get_or_create_credits

logger = logging.getLogger(__name__)


@login_required
def add_funds(request):
    credits = get_or_create_credits(request.user)
    gulf = not payments.stripe_allowed(request.user)
    return render(request, 'credits/add_funds.html', {
        'credits': credits,
        'gulf': gulf,                                      # riyal packs; online payment (SADAD) is not open yet
        'enabled': payments.is_enabled() and not gulf,
        'checkout_enabled': payments.checkout_enabled() and not gulf,
        'packs': payments.gulf_packs() if gulf else payments.packs(request.user),
        'recent': TopUp.objects.filter(user=request.user).exclude(status=TopUp.STATUS_EXPIRED)[:5],
    })


@login_required
@require_POST
def start_checkout(request):
    if not payments.checkout_enabled():
        messages.error(request, _('Online top-up is not available yet.'))
        return redirect('credits:add_funds')
    try:
        pack = int(request.POST.get('pack', ''))
    except ValueError:
        pack = 0
    # {CHECKOUT_SESSION_ID} is a Stripe placeholder and must stay un-encoded
    success = request.build_absolute_uri(reverse('credits:checkout_success')) + '?session_id={CHECKOUT_SESSION_ID}'
    cancel = request.build_absolute_uri(reverse('credits:checkout_cancel'))
    try:
        url = payments.create_checkout(request.user, pack, success, cancel)
    except ValueError:
        messages.error(request, _('Please choose one of the available amounts.'))
        return redirect('credits:add_funds')
    except payments.TooManyPending:
        messages.error(request, _('Too many unfinished payments. Please wait a little and try again.'))
        return redirect('credits:add_funds')
    except Exception:
        logger.exception('Could not start Stripe checkout')
        messages.error(request, _('We could not start the payment. Please try again.'))
        return redirect('credits:add_funds')
    return redirect(url)                      # to Stripe's hosted payment page


@login_required
def checkout_success(request):
    """
    Where Stripe sends the customer back. The webhook is the main path; this page also asks Stripe for the
    session (never trusting the URL) so the balance is already updated when the user lands here.
    """
    session_id = request.GET.get('session_id', '')
    topup = TopUp.objects.filter(user=request.user, stripe_session_id=session_id).first() if session_id else None
    if topup is None:
        # A Payment Link session gets its TopUp from the webhook, which may arrive a few seconds after the customer
        # is back: show "confirming" (the page reloads itself) unless the session is unknown or someone else's.
        if session_id.startswith('cs_') and payments.links_enabled() \
                and not TopUp.objects.filter(stripe_session_id=session_id).exists():
            return render(request, 'credits/checkout_result.html', {
                'topup': None, 'paid': False, 'pending': True, 'credits': get_or_create_credits(request.user),
            })
        return redirect('credits:add_funds')
    if topup.status == TopUp.STATUS_PENDING and payments.checkout_enabled():
        try:
            session = stripe.checkout.Session.retrieve(session_id, api_key=settings.STRIPE_SECRET_KEY)
            topup = payments.fulfill_session(session) or topup
        except Exception:
            logger.exception('Could not re-read Stripe session %s', session_id)
    return render(request, 'credits/checkout_result.html', {
        'topup': topup, 'paid': topup.status == TopUp.STATUS_PAID, 'credits': get_or_create_credits(request.user),
    })


@login_required
def checkout_cancel(request):
    messages.info(request, _('Payment cancelled. You have not been charged.'))
    return redirect('credits:add_funds')


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """Stripe → us. Authenticated only by the signature; everything else is rejected."""
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponse(status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.META.get('HTTP_STRIPE_SIGNATURE', ''), settings.STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest('invalid')
    try:
        payments.process_event(event)
    except Exception:
        logger.exception('Stripe event %s failed', event['id'])
        return HttpResponse(status=500)       # Stripe retries with backoff
    return HttpResponse('ok')

