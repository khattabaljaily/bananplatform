"""Minimal PayPal REST (Orders v2) client used for credit top-ups."""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

TIMEOUT = 20


class PayPalError(Exception):
    pass


def _url(path: str) -> str:
    return f'{settings.PAYPAL_API_BASE}{path}'


def get_access_token() -> str:
    try:
        resp = requests.post(
            _url('/v1/oauth2/token'),
            auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
            data={'grant_type': 'client_credentials'},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()['access_token']
    except (requests.RequestException, KeyError, ValueError) as exc:
        logger.exception('PayPal auth failed')
        raise PayPalError('PayPal authentication failed') from exc


def _request(method: str, path: str, *, json=None, request_id: str = '') -> dict:
    headers = {'Authorization': f'Bearer {get_access_token()}'}
    if request_id:
        headers['PayPal-Request-Id'] = request_id
    try:
        resp = requests.request(method, _url(path), json=json, headers=headers, timeout=TIMEOUT)
        data = resp.json() if resp.content else {}
    except (requests.RequestException, ValueError) as exc:
        logger.exception('PayPal request failed: %s %s', method, path)
        raise PayPalError('PayPal request failed') from exc
    if not resp.ok:
        logger.error('PayPal %s %s -> %s %s', method, path, resp.status_code, data)
        issue = ((data.get('details') or [{}])[0]).get('issue') or data.get('name') or ''
        raise PayPalError(f'{issue}: {data.get("message", "")}'.strip(': ') or f'PayPal error {resp.status_code}')
    return data


def create_order(*, payment_id: int, request_id: str, amount: str, currency: str,
                 description: str, return_url: str, cancel_url: str) -> dict:
    """
    Create an order; returns the PayPal response (contains `id` and `links`).
    `request_id` is PayPal's idempotency key and must be unique across every database using this PayPal
    app (a repeated key returns the earlier order), so callers pass a UUID, never a row id.
    """
    body = {
        'intent': 'CAPTURE',
        'purchase_units': [{
            'reference_id': str(payment_id),
            'custom_id': str(payment_id),
            'description': description[:127],
            'amount': {'currency_code': currency, 'value': amount},
        }],
        'payment_source': {
            'paypal': {
                'experience_context': {
                    'brand_name': 'ENJAZPLATFORM',
                    'user_action': 'PAY_NOW',
                    'shipping_preference': 'NO_SHIPPING',
                    'return_url': return_url,
                    'cancel_url': cancel_url,
                },
            },
        },
    }
    return _request('POST', '/v2/checkout/orders', json=body, request_id=request_id)


def approval_url(order: dict) -> str:
    for link in order.get('links', []):
        if link.get('rel') in ('payer-action', 'approve'):
            return link['href']
    raise PayPalError('No approval link in PayPal response')


def capture_order(order_id: str) -> dict:
    # PayPal answers 415 unless the request has a JSON body, even an empty one.
    return _request('POST', f'/v2/checkout/orders/{order_id}/capture', json={},
                    request_id=f'capture-{order_id}')


def get_order(order_id: str) -> dict:
    return _request('GET', f'/v2/checkout/orders/{order_id}')


def first_capture(order: dict) -> dict:
    """Return the first capture object from an order/capture response ({} if none)."""
    try:
        return order['purchase_units'][0]['payments']['captures'][0]
    except (KeyError, IndexError, TypeError):
        return {}


def verify_webhook(headers, event: dict) -> bool:
    """Verify a webhook delivery's signature with PayPal."""
    if not settings.PAYPAL_WEBHOOK_ID:
        return False
    body = {
        'auth_algo': headers.get('PAYPAL-AUTH-ALGO', ''),
        'cert_url': headers.get('PAYPAL-CERT-URL', ''),
        'transmission_id': headers.get('PAYPAL-TRANSMISSION-ID', ''),
        'transmission_sig': headers.get('PAYPAL-TRANSMISSION-SIG', ''),
        'transmission_time': headers.get('PAYPAL-TRANSMISSION-TIME', ''),
        'webhook_id': settings.PAYPAL_WEBHOOK_ID,
        'webhook_event': event,
    }
    try:
        data = _request('POST', '/v1/notifications/verify-webhook-signature', json=body)
    except PayPalError:
        return False
    return data.get('verification_status') == 'SUCCESS'
