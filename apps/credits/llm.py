"""
The one DeepSeek chat client for the whole platform.

Why central: every call is measured (credits.AIUsage) and bounded, so a service's price can be set above its
worst-case cost (see limits.py / pricing.py). Bounds enforced here:
  * max_tokens  – never above the service's `out_tokens` limit (or LLM_DEFAULT_MAX_TOKENS outside a priced service)
  * input size  – refused above the service's `in_tokens` limit (estimated from characters)
  * call count  – at most `calls × units` calls per charge
"""
import base64
import logging
import math
import time

import requests
from django.conf import settings
from django.utils.translation import gettext

from . import limits
from .usage import current, record_usage

logger = logging.getLogger(__name__)

RETRY_STATUS = (429, 500, 502, 503, 504)


def estimate_tokens(text: str) -> int:
    """Conservative token estimate (Arabic-safe). Used to cap inputs before spending money."""
    return math.ceil(len(text or '') / float(settings.ESTIMATE_CHARS_PER_TOKEN))


def _http_message(status: int) -> str:
    if status == 429:
        return gettext('The AI service is busy. Please try again in a minute.')
    if status == 400:
        return gettext('This image could not be processed. Try a clearer photo or a PDF.')
    return gettext('The AI service had a problem. Please try again.')


def _thinking() -> dict:
    return {} if getattr(settings, 'DEEPSEEK_THINKING', False) else {'thinking': {'type': 'disabled'}}


def _user_content(text: str, images: list | None):
    if not images:
        return text
    parts = [{'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(img).decode('ascii')}}
             for img in images]
    return parts + [{'type': 'text', 'text': text}]


def _fail(message: str, code: str = 'error') -> dict:
    """`error` is shown to the user (translated); `code` is for callers (config, too_long, calls, images, timeout, http_<n>)."""
    return {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': message, 'code': code}


def chat(system_prompt: str, user_prompt: str, *, temperature: float = 0.7, max_tokens: int | None = None,
         timeout: int = 60, retries: int = 1, service_key: str = '', images: list | None = None) -> dict:
    """Returns {'ok', 'content', 'tokens', 'finish', 'error'}. Never raises. `images` = JPEG bytes (vision services)."""
    if not settings.DEEPSEEK_API_KEY:
        logger.error('DEEPSEEK_API_KEY is not configured')
        return _fail(gettext('AI service is not configured.'), 'config')

    ctx = current()
    key = service_key or (ctx.service_key if ctx else '')
    limit = limits.for_service(key) if key else None
    if limit is not None and limit.model in (limits.DEEPSEEK, limits.VISION):
        if limit.in_tokens and estimate_tokens(system_prompt) + estimate_tokens(user_prompt) > limit.in_tokens:
            logger.warning('LLM input over the %s limit (%s tokens)', key, limit.in_tokens)
            return _fail(gettext('The input is too long for this service. Please shorten it and try again.'), 'too_long')
        if ctx is not None:
            ctx.calls += 1
            if ctx.calls > limit.calls * ctx.units:
                logger.error('LLM call limit exceeded for %s (%s calls, %s units)', key, ctx.calls, ctx.units)
                return _fail(gettext('This request needs more AI calls than it was charged for.'), 'calls')
        if images and len(images) > limit.images:
            logger.error('LLM image limit exceeded for %s (%s > %s)', key, len(images), limit.images)
            return _fail(gettext('Too many images for this service.'), 'images')
        cap = limit.out_tokens
        max_tokens = min(max_tokens or cap, cap)
    else:
        max_tokens = max_tokens or settings.LLM_DEFAULT_MAX_TOKENS

    payload = {
        'model': settings.DEEPSEEK_MODEL,
        'temperature': temperature,
        'max_tokens': max_tokens,
        **_thinking(),
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': _user_content(user_prompt, images)},
        ],
    }
    headers = {'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}', 'Content-Type': 'application/json'}
    error, code = gettext('The AI service had a problem. Please try again.'), 'unknown'
    for attempt in range(retries + 1):
        try:
            resp = requests.post(settings.DEEPSEEK_API_URL, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in RETRY_STATUS and attempt < retries:
                logger.warning('DeepSeek transient HTTP %s (attempt %s)', resp.status_code, attempt + 1)
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            data = resp.json()
            choice = data['choices'][0]
            content = (choice['message']['content'] or '').strip()
            usage = data.get('usage', {})
            record_usage(settings.DEEPSEEK_MODEL, usage, success=True, service_key=key)
            return {'ok': True, 'content': content, 'tokens': usage.get('total_tokens', 0),
                    'finish': choice.get('finish_reason') or '', 'error': None}
        except requests.Timeout:
            logger.error('DeepSeek API timeout (attempt %s)', attempt + 1)
            error, code = gettext('Request timed out. Please try again.'), 'timeout'
            if attempt < retries:
                continue
        except requests.HTTPError as exc:
            logger.error('DeepSeek API HTTP error: %s', exc)
            record_usage(settings.DEEPSEEK_MODEL, None, success=False, service_key=key)
            return _fail(_http_message(exc.response.status_code), f'http_{exc.response.status_code}')
        except Exception as exc:
            logger.exception('DeepSeek unexpected error')
            record_usage(settings.DEEPSEEK_MODEL, None, success=False, service_key=key)
            return _fail(gettext('The AI service had a problem. Please try again.'), 'unexpected')
    record_usage(settings.DEEPSEEK_MODEL, None, success=False, service_key=key)
    return _fail(error, code)
