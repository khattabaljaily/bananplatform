"""
Turn what a user typed for a product ("هونور 600", "hwawei mate 50 pro", "كامري ٢٠٢٤") into official English names
a photo archive can find. One tiny DeepSeek call; only used when the name as typed finds no picture.
"""
import json
import logging
import re

from apps.credits import llm

logger = logging.getLogger(__name__)

_PROMPTS = {
    'phone': 'a mobile phone / tablet / smartwatch',
    'car': 'a car (make, model and year)',
}


def canonical_names(raw: str, kind: str) -> dict:
    """
    Returns {'name': official English name, 'fallbacks': [closest alternatives, most similar first]}.
    Empty name when the model could not help. Never raises.
    """
    system = (
        f'The user typed the name of {_PROMPTS.get(kind, "a product")}. It may be Arabic, misspelled, abbreviated or '
        'missing the brand. Reply with ONLY a JSON object: {"name": "<official full English name incl. brand>", '
        '"fallbacks": ["<up to 3 closest alternatives that surely have photos on Wikimedia Commons, e.g. the same model '
        'without Pro/Max suffix, or the previous generation>"]}. No commentary. If you do not recognise it, still give '
        'your best guess of the brand and model.'
    )
    res = llm.chat(system, raw[:200], temperature=0, max_tokens=200, timeout=20, retries=0)
    if not res.get('ok'):
        return {'name': '', 'fallbacks': []}
    try:
        text = res['content']
        data = json.loads(text[text.find('{'):text.rfind('}') + 1])
        name = str(data.get('name') or '').strip()[:120]
        fallbacks = [str(x).strip()[:120] for x in (data.get('fallbacks') or []) if str(x).strip()][:3]
        return {'name': name, 'fallbacks': fallbacks}
    except Exception:
        logger.warning('Could not parse canonical names for %r', raw)
        return {'name': '', 'fallbacks': []}


def has_arabic(text: str) -> bool:
    return bool(re.search(r'[؀-ۿ]', text or ''))


def resolve_both(resolver, name_a: str, name_b: str, budget: float = 30.0):
    """
    Run `resolver(name) -> (url, approx)` for both names in parallel with a time budget, so a slow archive never keeps
    the user waiting long. A lookup that does not finish in time simply gives no picture.
    Returns ((url_a, approx_a), (url_b, approx_b)); url is '' when nothing was found.
    """
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
    pool = ThreadPoolExecutor(max_workers=2)
    futures = [pool.submit(resolver, name_a), pool.submit(resolver, name_b)]
    out = []
    for fut in futures:
        try:
            url, approx = fut.result(timeout=budget)
        except FutureTimeout:
            url, approx = None, False
        except Exception:
            logger.exception('Image lookup failed')
            url, approx = None, False
        out.append((url or '', bool(approx)))
    pool.shutdown(wait=False)
    return out[0], out[1]
