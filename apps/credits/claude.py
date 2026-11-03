"""
The Claude (Anthropic) chat client, next to llm.py (DeepSeek). Used by the paid tiers of the document translator.

Same contract as llm.chat: every call is measured (credits.AIUsage) and bounded by the service's limits
(limits.py): input size, number of calls, images and max_tokens. Never raises; returns
{'ok', 'content', 'tokens', 'finish', 'error', 'code'}.
"""
import base64
import logging

from django.conf import settings
from django.utils.translation import gettext

from . import limits
from .llm import estimate_tokens
from .usage import current, record_usage

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(getattr(settings, 'ANTHROPIC_API_KEY', ''))


def _fail(message: str, code: str = 'error') -> dict:
    return {'ok': False, 'content': '', 'tokens': 0, 'finish': '', 'error': message, 'code': code}


def _content(text: str, images: list | None, document: dict | None = None):
    """The message: the document block (a PDF or plain text, see enjaz_docai.source) first, then the images, then text."""
    if not images and not document:
        return text
    parts = [document] if document else []
    parts += [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                           'data': base64.standard_b64encode(img).decode('ascii')}}
              for img in images or []]
    return parts + [{'type': 'text', 'text': text}]


def _complete(client, params: dict):
    """Streamed (the SDK refuses long non-streaming requests); returns the final message."""
    with client.messages.stream(**params) as stream:
        return stream.get_final_message()


def chat(system_prompt: str, user_prompt: str, *, service_key: str = '', images: list | None = None,
         effort: str = 'low', timeout: int = 120, thinking: dict | None = None,
         max_tokens: int | None = None, document: dict | None = None) -> dict:
    """One Claude call for a priced service. `images` = JPEG bytes. The model comes from the service's limit."""
    import anthropic

    if not is_enabled():
        logger.error('ANTHROPIC_API_KEY is not configured')
        return _fail(gettext('AI service is not configured.'), 'config')

    ctx = current()
    key = service_key or (ctx.service_key if ctx else '')
    limit = limits.for_service(key) if key else None
    if limit is None or not limit.model.startswith('claude-'):
        logger.error('Claude called outside a Claude-priced service (%r)', key)
        return _fail(gettext('The AI service had a problem. Please try again.'), 'unpriced')

    if limit.in_tokens and estimate_tokens(system_prompt) + estimate_tokens(user_prompt) > limit.in_tokens:
        return _fail(gettext('The input is too long for this service. Please shorten it and try again.'), 'too_long')
    if ctx is not None:
        counts = ctx.__dict__.setdefault('claude_calls', {})        # per service key: a job may use several priced keys
        counts[key] = counts.get(key, 0) + 1
        if counts[key] > limit.calls * ctx.units:
            logger.error('Claude call limit exceeded for %s (%s calls, %s units)', key, counts[key], ctx.units)
            return _fail(gettext('This request needs more AI calls than it was charged for.'), 'calls')
    if images and len(images) > limit.images:
        return _fail(gettext('Too many images for this service.'), 'images')

    params = {
        'model': limit.model,
        'max_tokens': min(max_tokens or limit.out_tokens, limit.out_tokens),
        'system': system_prompt,
        'messages': [{'role': 'user', 'content': _content(user_prompt, images, document)}],
        'output_config': {'effort': effort},
    }
    if thinking:
        params['thinking'] = thinking

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=timeout, max_retries=1)
    try:
        resp = _complete(client, params)
    except anthropic.APITimeoutError:
        record_usage(limit.model, None, success=False, service_key=key)
        return _fail(gettext('Request timed out. Please try again.'), 'timeout')
    except anthropic.RateLimitError:
        record_usage(limit.model, None, success=False, service_key=key)
        return _fail(gettext('The AI service is busy. Please try again in a minute.'), 'http_429')
    except anthropic.APIError:
        logger.exception('Claude API error')
        record_usage(limit.model, None, success=False, service_key=key)
        return _fail(gettext('The AI service had a problem. Please try again.'), 'api')

    u = resp.usage
    prompt_tokens = (u.input_tokens or 0) + (getattr(u, 'cache_creation_input_tokens', 0) or 0) \
        + (getattr(u, 'cache_read_input_tokens', 0) or 0)
    usage = {'prompt_tokens': prompt_tokens, 'completion_tokens': u.output_tokens or 0,
             'prompt_cache_hit_tokens': getattr(u, 'cache_read_input_tokens', 0) or 0}
    record_usage(limit.model, usage, success=True, service_key=key)

    text = ''.join(b.text for b in resp.content if b.type == 'text').strip()
    if resp.stop_reason == 'refusal':
        return _fail(gettext('The AI service could not process this document.'), 'refusal')
    if resp.stop_reason == 'max_tokens':
        return _fail(gettext('The result was too long to produce. Try a shorter document.'), 'max_tokens')
    return {'ok': True, 'content': text, 'tokens': prompt_tokens + usage['completion_tokens'],
            'finish': resp.stop_reason or '', 'error': None}
