import json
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

from . import payments, paypal, paypal_payments
from .models import TopUp
from .utils import get_or_create_credits

logger = logging.getLogger(__name__)


@login_required
def add_funds(request):
    credits = get_or_create_credits(request.user)
    return render(request, 'credits/add_funds.html', {
        'credits': credits,
        'enabled': payments.is_enabled(),
        'paypal_enabled': paypal_payments.is_enabled(),
        'packs': payments.packs(request.user),
        'recent': TopUp.objects.filter(user=request.user).exclude(status=TopUp.STATUS_EXPIRED)[:5],
    })


@login_required
@require_POST
def start_checkout(request):
    if not payments.is_enabled():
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
        return redirect('credits:add_funds')
    if topup.status == TopUp.STATUS_PENDING and payments.is_enabled():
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


@login_required
@require_POST
def paypal_start(request):
    if not paypal_payments.is_enabled():
        messages.error(request, _('Online top-up is not available yet.'))
        return redirect('credits:add_funds')
    try:
        pack = int(request.POST.get('pack', ''))
    except ValueError:
        pack = 0
    return_url = request.build_absolute_uri(reverse('credits:paypal_return'))
    cancel_url = request.build_absolute_uri(reverse('credits:paypal_cancel'))
    try:
        url = paypal_payments.create_checkout(request.user, pack, return_url, cancel_url)
    except ValueError:
        messages.error(request, _('Please choose one of the available amounts.'))
        return redirect('credits:add_funds')
    except payments.TooManyPending:
        messages.error(request, _('Too many unfinished payments. Please wait a little and try again.'))
        return redirect('credits:add_funds')
    except Exception:
        logger.exception('Could not start PayPal checkout')
        messages.error(request, _('We could not start the payment. Please try again.'))
        return redirect('credits:add_funds')
    return redirect(url)                      # to PayPal's approval page


@login_required
def paypal_return(request):
    """PayPal sends the customer back with ?token=<order id>; capture it here (the webhook is the backup path)."""
    order_id = request.GET.get('token', '')
    topup = TopUp.objects.filter(user=request.user, paypal_order_id=order_id).first() if order_id else None
    if topup is None:
        return redirect('credits:add_funds')
    if topup.status == TopUp.STATUS_PENDING and paypal_payments.is_enabled():
        note = ''
        try:
            try:
                result = paypal.capture_order(order_id, topup.pk)
            except paypal.PayPalError as exc:
                note = f'PayPal capture failed: {exc}'
                result = paypal.get_order(order_id)       # may already be captured (reload / earlier attempt)
            cap = paypal.first_capture(result)
            if cap.get('status') != 'COMPLETED':
                note = note or f'PayPal capture status: {cap.get("status") or result.get("status")} {cap.get("status_details", "")}'.strip()
            topup = paypal_payments.fulfill_capture(topup.pk, cap)
        except Exception as exc:
            logger.exception('Could not capture PayPal order %s', order_id)
            note = f'Error while capturing: {exc}'
        if note and topup.status == TopUp.STATUS_PENDING:
            logger.warning('PayPal TopUp %s still pending: %s', topup.pk, note)
            TopUp.objects.filter(pk=topup.pk, status=TopUp.STATUS_PENDING).update(note=note[:1000])
            topup.note = note
    return render(request, 'credits/checkout_result.html', {
        'topup': topup, 'paid': topup.status == TopUp.STATUS_PAID, 'credits': get_or_create_credits(request.user),
    })


@login_required
def paypal_cancel(request):
    TopUp.objects.filter(user=request.user, paypal_order_id=request.GET.get('token', '__none__'),
                         status=TopUp.STATUS_PENDING).update(status=TopUp.STATUS_EXPIRED, note='Cancelled by the user')
    messages.info(request, _('Payment cancelled. You have not been charged.'))
    return redirect('credits:add_funds')


@csrf_exempt
@require_POST
def paypal_webhook(request):
    """PayPal → us. Authenticated only by PayPal's signature check; everything else is rejected."""
    if not settings.PAYPAL_WEBHOOK_ID:
        return HttpResponse(status=503)
    try:
        event = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest('invalid')
    if not paypal.verify_webhook(request.headers, event):
        return HttpResponseBadRequest('invalid')
    try:
        paypal_payments.process_event(event)
    except Exception:
        logger.exception('PayPal event %s failed', event.get('id'))
        return HttpResponse(status=500)       # PayPal retries
    return HttpResponse('ok')
