"""
The document services (translator, summarizer, OCR, PDF to Word) run and are priced through enjaz-docai, the shared
library of Enjaz's document AI, so the same service works and costs the same in every Enjaz app.

    chat            the `chat` enjaz-docai calls: one Claude call through apps/credits/claude.py, so it is bounded by
                    the limits of the service being charged (limits.py) and recorded like every other call
    quote           what one document costs: the service's fixed price + the price of a dense page (a full A4 page of
                    Arabic text, ServiceCost.base_cost) for every dense page the document is worth (its pages and the
                    tokens of its text: enjaz_docai.pricing.page_units); a scan or a photo counts as dense pages
    charge_or_quote the two steps of a request: without the customer's confirmation of that exact price it only
                    answers the price; with it, it charges it

Prices: enjaz-docai holds the costs only; the price is enjaz_docai.pricing.sale_price_usd with settings.DOC_PRICE_RULES
(owner's rule: after every cost the net profit is half the total cost).
"""
import hashlib
import logging
import math
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from enjaz_docai import pricing

logger = logging.getLogger(__name__)

# Enjaz Platform's service keys -> the shared cost list's
SERVICES = {
    'translate': 'translate_document', 'translate_pdf': 'translate_formatted', 'translate_premium': 'translate_premium',
    'summarize': 'summarize_document', 'summarize_pdf': 'summarize_formatted', 'summarize_premium': 'summarize_premium',
    'ocr_extract': 'ocr_text', 'pdf_to_word_cleaner': 'pdf_to_word', 'pdf_cleaner_premium': 'pdf_to_word_premium',
}
MAX_PAGES = 10                 # pages read and paid for, at most (the shared cost list's max_pages)
DENSE_PAGE_TOKENS = 2100       # the text of a dense page: a document without pages (.docx) is cut in pages of this size
MIN_CHARS_A_PAGE = 40          # less text than this on average: a scan (its pages count as dense ones)
POINTS_PER_DOLLAR = 1000
COUNT_MODEL = 'claude-opus-5-5'


def premium_workers() -> int:
    """Pages of a design option built at the same time (settings.TRANSLATE_PREMIUM_WORKERS)."""
    return max(1, int(getattr(settings, 'TRANSLATE_PREMIUM_WORKERS', 5)))


def is_document_service(service_key: str) -> bool:
    return service_key in SERVICES


def spec(service_key: str) -> dict:
    return pricing.services()[SERVICES[service_key]]


def _rules() -> dict:
    rules = getattr(settings, 'DOC_PRICE_RULES', {})
    out = {k: Decimal(str(rules.get(k, 0))) for k in ('failures', 'card_fees', 'tax')}
    out['profit'] = Decimal(str(rules.get('profit', pricing.DEFAULT_PROFIT)))
    return out


def _points(usd: Decimal) -> int:
    return int((usd * POINTS_PER_DOLLAR).to_integral_value())


PRICE_STEP_USD = '0.001'       # one point: a page's price keeps its difference from the next option's


def page_price_points(service_key: str) -> int:
    """The default price of a dense page (ServiceCost.base_cost; an admin may change it)."""
    return _points(pricing.sale_price_usd(pricing.cost_usd(SERVICES[service_key]), step=PRICE_STEP_USD, **_rules()))


def fixed_points(service_key: str) -> int:
    """What a run pays once, whatever the document's length (the summary itself, the instructions, the PDF)."""
    cost = Decimal(str(spec(service_key)['per_page'].get('fixed_cost_usd', 0)))
    return _points(pricing.sale_price_usd(cost, step=PRICE_STEP_USD, **_rules())) if cost else 0


# ── The size of a document ─────────────────────────────────────────────────────────────────────────────────────────
def count_tokens(text: str) -> int:
    """The provider's free token count of `text` (cached), else a local estimate that is never below it."""
    estimate = pricing.estimate_tokens(text)
    key = getattr(settings, 'ANTHROPIC_API_KEY', '')
    if not key or not text:
        return estimate
    cache_key = 'docai:tokens:' + hashlib.sha256(text.encode('utf-8')).hexdigest()
    counted = cache.get(cache_key)
    if counted is None:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=key, timeout=20, max_retries=1)
            counted = client.messages.count_tokens(model=COUNT_MODEL, messages=[{'role': 'user', 'content': text}]).input_tokens - 8
            cache.set(cache_key, counted, 24 * 3600)
        except Exception:
            logger.warning('Token count failed; using the local estimate', exc_info=True)
            return estimate
    return max(int(counted), 1)


def pdf_pages(pdf_bytes: bytes) -> int:
    import fitz
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        return doc.page_count


def first_pages(pdf_bytes: bytes, n: int = MAX_PAGES) -> bytes:
    """The PDF cut to its first `n` pages (unchanged when it is not longer)."""
    import fitz
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        if doc.page_count <= n:
            return pdf_bytes
        doc.select(list(range(n)))
        return doc.tobytes()


def pdf_text(pdf_bytes: bytes, n: int = MAX_PAGES) -> str:
    import fitz
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        return '\n'.join(doc[i].get_text() for i in range(min(n, doc.page_count)))


def size_of_text(text: str, pages: int | None = None) -> dict:
    """{'pages', 'text_tokens' (None: a scan), 'script', 'text_only'} of a document's text. Without `pages` (a .docx,
    pasted text: sent to the model as text, no page image) its text is cut in dense pages."""
    text_only = pages is None
    tokens = count_tokens(text) if text and text.strip() else 0
    if pages is None:
        pages = max(1, math.ceil(tokens / DENSE_PAGE_TOKENS))
    if len(''.join((text or '').split())) < MIN_CHARS_A_PAGE * max(pages, 1):
        return {'pages': pages, 'text_tokens': None, 'script': '', 'text_only': False}
    return {'pages': pages, 'text_tokens': tokens, 'script': pricing.script_of(text), 'text_only': text_only}


def size_of_pdf(pdf_bytes: bytes) -> dict:
    """The size of the pages that will be read (at most MAX_PAGES), and 'pages_total' of the file."""
    total = pdf_pages(pdf_bytes)
    size = size_of_text(pdf_text(pdf_bytes), min(total, MAX_PAGES))
    size['pages_total'] = total
    return size


def size_of_image() -> dict:
    return {'pages': 1, 'text_tokens': None, 'script': '', 'text_only': False}


# ── Price ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def quote(service_key: str, size: dict, target_language: str = '') -> dict:
    """{'points', 'units', 'pages'}: the price of this document for the service, and what it is worth in dense pages."""
    from .models import ServiceCost
    pages = min(max(int(size.get('pages') or 1), 1), MAX_PAGES)
    units = pricing.page_units(spec(service_key), pages, size.get('text_tokens'),
                               source_script=size.get('script') or 'latin', target_language=target_language,
                               text_only=bool(size.get('text_only')))
    page_points = ServiceCost.get_cost(service_key)
    points = fixed_points(service_key) + max(1, math.ceil(page_points * units))
    from . import edition
    if edition.is_gulf():            # Gulf edition: the fixed part in riyals, and the whole run rounded up to a whole riyal
        fixed = edition.usd_points_to_qar_points(fixed_points(service_key)) if fixed_points(service_key) else 0
        points = edition._whole_riyal_points(fixed + max(1, math.ceil(page_points * units)))
    return {'points': points, 'units': units, 'pages': pages}


def confirmed(request, points: int) -> bool:
    """The customer pressed the button that showed this exact price (the page sends it back as `confirm`)."""
    return request.POST.get('confirm') == str(points)


def charge_or_quote(request, service_key: str, size: dict, target_language: str = ''):
    """(charge result or None, JSON response or None). Until the customer confirms this exact price (POST `confirm`
    = the price in points) nothing is charged: the answer is the price, shown before the work starts."""
    from django.http import JsonResponse
    from .utils import check_and_deduct, credit_error_response, format_usd
    from . import guards
    if (reason := guards.blocked_reason(request.user)):          # blocked (budget, rate limit): said before any price
        return None, credit_error_response({'error_code': reason, 'cost': 0, 'balance': 0})
    q = quote(service_key, size, target_language)
    if not confirmed(request, q['points']):
        return None, JsonResponse({'ok': True, 'quote': True, 'cost': q['points'], 'cost_label': format_usd(q['points']),
                                   'pages': q['pages'], 'units': str(q['units'])})
    cr = check_and_deduct(request.user, service_key, cost=q['points'])
    if not cr['ok']:
        return None, credit_error_response(cr)
    cr['pages'] = q['pages']
    return cr, None


# ── The AI ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def chat(system, user, *, task='', images=None, document=None, effort='low', timeout=120, max_tokens=None, **_):
    """The `chat` enjaz-docai calls: one Claude call for the service being charged (the job's usage context)."""
    from . import claude
    from .usage import current
    ctx = current()
    return claude.chat(system, user, service_key=ctx.service_key if ctx else '', images=images, effort=effort,
                       timeout=timeout, max_tokens=max_tokens, document=document)


def pdf_bytes_of(data: bytes) -> bytes:
    return first_pages(data) if data[:5] == b'%PDF-' else data


# ── The AI through enjaz-docai-api (settings.DOCAI_MODE == 'api') ─────────────────────────────────────────────────────
PRICE_TOLERANCE_POINTS = 10          # one cent: this app rounds a run's price differently from the API (and an admin may change a row)


def api_enabled() -> bool:
    from . import docai_api
    return docai_api.enabled()


def _api_input(source: dict | None, name: str, raw: bytes | None):
    """(file name, bytes, text) to send: a `source` of enjaz_docai.source (a PDF as base64, a text, or photos) or a file."""
    import base64
    if source is None:
        return name, raw, None
    block = source.get('document')
    if block and block['source']['type'] == 'text':
        return 'text.txt', None, block['source']['data']
    if block:
        return 'document.pdf', base64.b64decode(block['source']['data']), None
    return 'photo.jpg', source['images'][0], None


def api_run(option: str, *, source: dict | None = None, name: str = '', raw: bytes | None = None, **fields) -> dict:
    """The same work as the enjaz-docai call it replaces, done by enjaz-docai-api: {'ok': True, 'job', 'files'} or
    {'ok': False, 'error', 'code'}. The wallet, the refund and the stored result stay in this app."""
    from django.utils.translation import gettext
    from . import docai_api
    try:
        file_name, data, text = _api_input(source, name, raw)
        job, files = docai_api.run(option, file_name, data, text, **fields)
    except docai_api.ApiError as exc:
        logger.error('enjaz-docai-api refused or failed (%s): %s', exc.code, exc)
        return {'ok': False, 'error': gettext('The AI service had a problem. Please try again.'), 'code': exc.code}
    _record_api_usage(job)
    if job['status'] != 'done':
        code = (job.get('error') or {}).get('code', 'api')
        message = (job.get('error') or {}).get('message', '')
        if code not in ('no_text', 'empty'):
            message = gettext('The AI service had a problem. Please try again.')
        return {'ok': False, 'error': message, 'code': code}
    _check_api_price(job)
    return {'ok': True, 'job': job, 'files': files}


def api_text(option: str, *, source: dict, **fields) -> dict:
    """A translation or a summary through the API: {'ok', 'content', 'error'} like enjaz-docai's own functions."""
    result = api_run(option, source=source, **fields)
    if not result['ok']:
        return {'ok': False, 'content': '', 'error': result['error'], 'code': result['code']}
    return {'ok': True, 'content': result['job']['text'], 'error': None}


def _record_api_usage(job: dict):
    """Record the job's tokens like the calls this app made itself, so the guards and the cost reports stay right."""
    from . import limits
    from .usage import current, record_usage
    ctx = current()
    limit = limits.for_service(ctx.service_key) if ctx else None
    if limit is None:
        return
    usage = job.get('usage') or {}
    record_usage(limit.model, {'prompt_tokens': usage.get('input_tokens', 0), 'completion_tokens': usage.get('output_tokens', 0)},
                 success=job['status'] == 'done', service_key=ctx.service_key)


def _check_api_price(job: dict):
    """This app and the API price a run with the same formula and rules but round differently, so they may differ by a
    cent or two. Charging clearly less than the API's price for the same run is a loss: say so."""
    from .usage import current
    ctx = current()
    paid = getattr(ctx, 'paid', 0)
    if not paid or job.get('price_usd') is None:
        return                                           # a free run, or no price to compare
    expected = _points(Decimal(job['price_usd']))
    if paid < expected - PRICE_TOLERANCE_POINTS:
        logger.warning('Service %s charged %s points, but enjaz-docai-api prices the run at %s points',
                       ctx.service_key, paid, expected)
