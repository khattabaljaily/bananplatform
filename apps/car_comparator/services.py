import logging
import json
import re
import html
from urllib.parse import unquote
from typing import Optional

import requests
from apps.credits import llm

logger = logging.getLogger(__name__)

_TIMEOUT = 60
_WIKI_API_URL = 'https://en.wikipedia.org/w/api.php'
_COMMONS_API_URL = 'https://commons.wikimedia.org/w/api.php'
_BING_IMAGES_URL = 'https://www.bing.com/images/search'
_WIKI_HEADERS = {
    'User-Agent': 'THEHUB-CarComparator/1.0 (contact: admin@thehub.local)'
}

_ARABIC_DIGITS_MAP = str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')
_AR_EN_REPLACEMENTS = {
    'سيارة': ' ',
    'تويوتا': 'toyota',
    'هوندا': 'honda',
    'هيونداي': 'hyundai',
    'كيا': 'kia',
    'مازدا': 'mazda',
    'نيسان': 'nissan',
    'شيفروليه': 'chevrolet',
    'فورد': 'ford',
    'مرسيدس': 'mercedes',
    'مرسيدس بنز': 'mercedes benz',
    'بي ام دبليو': 'bmw',
    'لكزس': 'lexus',
    'اودي': 'audi',
    'أودي': 'audi',
    'فولكس واجن': 'volkswagen',
    'جيب': 'jeep',
    'رانج روفر': 'range rover',
    'لاند روفر': 'land rover',
    'بورش': 'porsche',
    'تسلا': 'tesla',
    'جيلي': 'geely',
    'ام جي': 'mg',
    'جي ام سي': 'gmc',
    'الفئة': 'series',
    'موديل': 'model',
}


def _http_get(url: str, *, params: Optional[dict] = None, headers: Optional[dict] = None, timeout: int = 12, retries: int = 2):
    last_error = None
    for _ in range(retries):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
    raise last_error


def _normalize_text(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r'\([^)]*\)', ' ', value)
    value = re.sub(r'[^a-z0-9\s+-]', ' ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    return value


def _tokens(value: str) -> list[str]:
    stopwords = {'car', 'cars', 'sedan', 'suv', 'coupe', 'hatchback', 'the', 'and'}
    filtered = []
    for token in _normalize_text(value).split():
        if len(token) < 2 or token in stopwords:
            continue
        if token.isdigit() and len(token) == 4 and 1950 <= int(token) <= 2100:
            continue
        filtered.append(token)
    return filtered


def _build_car_queries(car_name: str) -> list[str]:
    source = (car_name or '').strip()
    if not source:
        return []

    normalized = source.translate(_ARABIC_DIGITS_MAP).lower().replace('ـ', ' ')
    converted = normalized
    for ar_text, en_text in _AR_EN_REPLACEMENTS.items():
        converted = converted.replace(ar_text, en_text)
    converted = re.sub(r'\s+', ' ', converted).strip()

    queries = [source]
    if converted and converted != source.lower():
        queries.append(converted)

    no_year_source = re.sub(r'\b(19\d{2}|20\d{2}|2100)\b', ' ', source)
    no_year_source = re.sub(r'\s+', ' ', no_year_source).strip()
    if no_year_source and no_year_source not in queries:
        queries.append(no_year_source)

    no_year_converted = re.sub(r'\b(19\d{2}|20\d{2}|2100)\b', ' ', converted)
    no_year_converted = re.sub(r'\s+', ' ', no_year_converted).strip()
    if no_year_converted and no_year_converted not in queries:
        queries.append(no_year_converted)

    return queries


def _is_reasonable_title_match(car_name: str, title: str) -> bool:
    name_tokens = _tokens(car_name)
    title_tokens = set(_tokens(title))
    if not name_tokens or not title_tokens:
        return False

    hits = sum(1 for token in name_tokens if token in title_tokens)
    ratio = hits / len(name_tokens)
    if len(name_tokens) <= 2:
        return ratio >= 1.0
    return ratio >= 0.67


def _is_reasonable_image_match(car_name: str, image_url: str) -> bool:
    name_tokens = _tokens(car_name)
    if not name_tokens:
        return False

    decoded = _normalize_text(unquote(image_url))
    blocked = ('logo', 'badge', 'emblem', 'interior', 'dashboard', 'steering', 'wheel', 'engine', 'render', 'concept')
    if any(marker in decoded for marker in blocked):
        return False

    hits = [token for token in name_tokens if token in decoded]
    if len(name_tokens) <= 2:
        return len(hits) >= 1

    has_digit = any(any(ch.isdigit() for ch in token) for token in name_tokens)
    if has_digit:
        return len(hits) >= 2 and any(any(ch.isdigit() for ch in token) for token in hits)
    return len(hits) >= 2


def _thumbnail_from_titles(title: str) -> tuple[Optional[str], Optional[str]]:
    params = {
        'action': 'query',
        'format': 'json',
        'prop': 'pageimages',
        'piprop': 'thumbnail',
        'pithumbsize': 1000,
        'redirects': 1,
        'titles': title,
    }
    resp = _http_get(_WIKI_API_URL, params=params, headers=_WIKI_HEADERS, timeout=12, retries=2)
    pages = resp.json().get('query', {}).get('pages', {})
    for page in pages.values():
        thumb = page.get('thumbnail', {})
        source = thumb.get('source')
        if source and source.startswith('http'):
            return source, page.get('title')
    return None, None


def _thumbnail_from_commons_files(car_name: str) -> Optional[str]:
    base_name = car_name.split('(')[0].strip()
    queries = [
        f'"{base_name}" front',
        f'"{base_name}" car',
        f'"{base_name}"',
    ]

    for query in queries:
        params = {
            'action': 'query',
            'format': 'json',
            'generator': 'search',
            'gsrsearch': query,
            'gsrlimit': 12,
            'gsrnamespace': 6,
            'prop': 'imageinfo',
            'iiprop': 'url',
            'iiurlwidth': 1200,
        }
        try:
            resp = _http_get(_COMMONS_API_URL, params=params, headers=_WIKI_HEADERS, timeout=12, retries=2)
            pages = resp.json().get('query', {}).get('pages', {})
            ranked = sorted(pages.values(), key=lambda p: p.get('index', 10_000))

            for page in ranked:
                title = page.get('title', '')
                infos = page.get('imageinfo') or []
                if not infos:
                    continue
                image_url = infos[0].get('thumburl') or infos[0].get('url')
                if (
                    image_url
                    and image_url.startswith('http')
                    and _is_reasonable_title_match(car_name, title)
                    and _is_reasonable_image_match(car_name, image_url)
                ):
                    return image_url
        except Exception:
            logger.exception('Commons car image lookup failed for %s', query)

    return None


def _thumbnail_from_wikipedia_titles(car_name: str) -> Optional[str]:
    base_name = car_name.split('(')[0].strip()
    candidates = [
        base_name,
        f'{base_name} car',
        f'{base_name} automobile',
    ]

    for title in candidates:
        try:
            source, resolved_title = _thumbnail_from_titles(title)
            if (
                source
                and resolved_title
                and _is_reasonable_title_match(car_name, resolved_title)
                and _is_reasonable_image_match(car_name, source)
            ):
                return source
        except Exception:
            logger.exception('Wikipedia car image lookup failed for %s', title)

    return None


def _thumbnail_from_bing_images(car_name: str) -> Optional[str]:
    params = {
        'q': car_name,
        'form': 'HDRSC2',
        'first': '1',
        'tsc': 'ImageBasicHover',
    }
    headers = {
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept-Language': 'en-US,en;q=0.9',
    }

    try:
        resp = _http_get(_BING_IMAGES_URL, params=params, headers=headers, timeout=14, retries=2)
        text = resp.text
    except Exception:
        logger.exception('Bing image lookup failed for %s', car_name)
        return None

    best_score = -1
    best_url = None

    chunks = re.findall(r'm="(\{.*?\})"', text)
    for raw_chunk in chunks[:50]:
        try:
            data = json.loads(html.unescape(raw_chunk))
        except Exception:
            continue

        image_url = data.get('murl') or data.get('imgurl')
        if not image_url or not str(image_url).startswith('http'):
            continue

        page_url = data.get('purl', '')
        if not _is_reasonable_image_match(car_name, str(image_url)):
            continue

        score = 0
        haystack = _normalize_text(f'{image_url} {page_url}')
        for token in _tokens(car_name):
            if token in haystack:
                score += 2
        if 'car' in haystack or 'auto' in haystack:
            score += 1

        if score > best_score:
            best_score = score
            best_url = str(image_url)

    return best_url


def get_car_image_url(car_name: str) -> Optional[str]:
    """
    Fetch a representative car image URL without storing media.
    Source order: Wikimedia Commons -> Wikipedia.
    """
    if not car_name:
        return None

    for query in _build_car_queries(car_name):
        commons = _thumbnail_from_commons_files(query)
        if commons:
            return commons

    for query in _build_car_queries(car_name):
        wiki = _thumbnail_from_wikipedia_titles(query)
        if wiki:
            return wiki

    for query in _build_car_queries(car_name):
        bing = _thumbnail_from_bing_images(query)
        if bing:
            return bing

    return None


def resolve_car_image(car_name: str) -> tuple[Optional[str], bool]:
    """(image URL, approximate?) - see comparator.services.resolve_device_image."""
    from apps.core.imagenames import canonical_names, has_arabic
    if not has_arabic(car_name):
        url = get_car_image_url(car_name)
        if url:
            return url, False
    names = canonical_names(car_name, 'car')
    if names['name']:
        url = get_car_image_url(names['name'])
        if url:
            return url, False
    for alt in names['fallbacks']:
        url = get_car_image_url(alt)
        if url:
            return url, True
    return None, False


def compare_cars(car_a: str, car_b: str, output_lang: str = 'ar') -> dict:
    if output_lang == 'ar':
        lang_instruction = 'اكتب المقارنة كاملةً باللغة العربية. لا تستخدم أي كلمات إنجليزية داخل العناوين.'
        h = {
            'specs': '## المواصفات الأساسية',
            'perf': '## الأداء والاعتمادية',
            'fuel': '## استهلاك الوقود والتشغيل',
            'safety': '## الأمان والراحة',
            'family': '## الاستخدام العائلي واليومي',
            'price': '## السعر والقيمة مقابل المال',
            'verdict': '## الحكم النهائي',
        }
    else:
        lang_instruction = 'Write the full comparison in English.'
        h = {
            'specs': '## Core Specifications',
            'perf': '## Performance & Reliability',
            'fuel': '## Fuel Economy & Running Cost',
            'safety': '## Safety & Comfort',
            'family': '## Daily Family Use',
            'price': '## Price & Value for Money',
            'verdict': '## Final Verdict',
        }

    system_prompt = f"""You are an expert automotive reviewer.
{lang_instruction}
Be practical and decisive. Use these exact section headers:

{h['specs']}
Provide a side-by-side table for: Engine, Horsepower, Transmission, Drivetrain, Fuel Economy, Seating, Trunk Space, Safety Features.

{h['perf']}
2-3 sentences on acceleration, driving feel, and long-term reliability.

{h['fuel']}
1-2 sentences on fuel efficiency and maintenance expectations.

{h['safety']}
1-2 sentences on safety technologies and comfort.

{h['family']}
1-2 sentences on space, practicality, and city/highway suitability.

{h['price']}
1-2 sentences on value against ownership cost.

{h['verdict']}
Pick a clear winner and mention who each car suits best."""

    result = llm.chat(system_prompt, f'Compare these two cars: {car_a} vs {car_b}', temperature=0.35, max_tokens=2200, timeout=_TIMEOUT)
    if result['ok']:
        return {'ok': True, 'content': result['content']}
    return {'ok': False, 'error': result['error']}
