"""
Phone / Device Comparator — AI service via DeepSeek.
"""
import logging
import re
from urllib.parse import unquote
from typing import Optional

import requests
from apps.credits import llm

logger = logging.getLogger(__name__)

_TIMEOUT = 60
_WIKI_API_URL = 'https://en.wikipedia.org/w/api.php'
_COMMONS_API_URL = 'https://commons.wikimedia.org/w/api.php'
_WIKI_HEADERS = {
    'User-Agent': 'THEHUB-DeviceComparator/1.0 (contact: admin@thehub.local)'
}
_GSMARENA_URL = 'https://www.gsmarena.com/results.php3'
_GSMARENA_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Accept-Language': 'en-US,en;q=0.9',
}


def _http_get(url: str, *, params: Optional[dict] = None, headers: Optional[dict] = None, timeout: int = 15, retries: int = 2):
    last_error = None
    for _ in range(retries):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
    raise last_error

_ARABIC_DIGITS_MAP = str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')
_AR_EN_REPLACEMENTS = {
    'هاتف': ' ',
    'موبايل': ' ',
    'آيفون': 'iphone',
    'ايفون': 'iphone',
    'أيفون': 'iphone',
    'ايفـون': 'iphone',
    'سامسونج': 'samsung',
    'شاومي': 'xiaomi',
    'شياومي': 'xiaomi',
    'هواوي': 'huawei',
    'اونر': 'honor',
    'هونر': 'honor',
    'ريلمي': 'realme',
    'ريدمي': 'redmi',
    'ون بلس': 'oneplus',
    'ونبلس': 'oneplus',
    'جوجل': 'google',
    'ناثينج': 'nothing',
    'نوثينج': 'nothing',
    'أوبو': 'oppo',
    'اوبو': 'oppo',
    'فيفو': 'vivo',
    'انفنيكس': 'infinix',
    'إنفنيكس': 'infinix',
    'تكنو': 'tecno',
    'موتورولا': 'motorola',
    'سوني': 'sony',
    'نوكيا': 'nokia',
    'لينوفو': 'lenovo',
    'أسوس': 'asus',
    'اسوس': 'asus',
    'نوت': 'note',
    'رينو': 'reno',
    'ماجيك': 'magic',
    'جالاكسي': 'galaxy',
    'هوت': 'hot',
    'باد': 'pad',
    'بيكسل': 'pixel',
    'برو ماكس': 'pro max',
    'برو': 'pro',
    'ماكس': 'max',
    'الترا': 'ultra',
    'بلس': 'plus',
}


def _extract_thumbnail_from_pages(pages: dict) -> tuple[Optional[str], Optional[str]]:
    for page in pages.values():
        thumb = page.get('thumbnail', {})
        source = thumb.get('source')
        if source and source.startswith('http'):
            return source, page.get('title')
    return None, None


def _thumbnail_from_titles(title: str) -> tuple[Optional[str], Optional[str]]:
    params = {
        'action': 'query',
        'format': 'json',
        'prop': 'pageimages',
        'piprop': 'thumbnail',
        'pithumbsize': 700,
        'redirects': 1,
        'titles': title,
    }
    resp = _http_get(_WIKI_API_URL, params=params, headers=_WIKI_HEADERS, timeout=12, retries=2)
    pages = resp.json().get('query', {}).get('pages', {})
    return _extract_thumbnail_from_pages(pages)


def _normalize_text(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r'\([^)]*\)', ' ', value)
    value = re.sub(r'[^a-z0-9\s+-]', ' ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    return value


def _build_gsmarena_queries(device_name: str) -> list[str]:
    source = (device_name or '').strip()
    if not source:
        return []

    normalized = source.translate(_ARABIC_DIGITS_MAP).lower()
    normalized = normalized.replace('ـ', ' ')

    converted = normalized
    for ar_text, en_text in _AR_EN_REPLACEMENTS.items():
        converted = converted.replace(ar_text, en_text)

    converted = re.sub(r'\s+', ' ', converted).strip()

    candidates = [source]
    if converted and converted != source.lower():
        candidates.append(converted)

    compact = re.sub(r'\s+', ' ', converted).strip()
    if compact and compact not in candidates:
        candidates.append(compact)

    return candidates


def _tokens(value: str) -> list[str]:
    stopwords = {'phone', 'smartphone', 'mobile', 'the', 'and'}
    return [t for t in _normalize_text(value).split() if len(t) >= 2 and t not in stopwords]


def _is_reasonable_title_match(device_name: str, title: str) -> bool:
    device_tokens = _tokens(device_name)
    title_tokens = set(_tokens(title))

    if not device_tokens or not title_tokens:
        return False

    hits = sum(1 for token in device_tokens if token in title_tokens)
    ratio = hits / len(device_tokens)

    if len(device_tokens) <= 2:
        return ratio >= 1.0
    return ratio >= 0.75


def _is_reasonable_image_match(device_name: str, image_url: str) -> bool:
    device_tokens = _tokens(device_name)
    if not device_tokens:
        return False

    decoded_url = _normalize_text(unquote(image_url))
    noisy_markers = ('vp9', 'fps', '00 00', 'screenshot', 'frame')
    if any(marker in decoded_url for marker in noisy_markers):
        return False

    hits = [token for token in device_tokens if token in decoded_url]
    has_digit_token_in_query = any(any(ch.isdigit() for ch in token) for token in device_tokens)

    if len(device_tokens) <= 2:
        return len(hits) >= 1

    if has_digit_token_in_query:
        has_model_token = any(any(ch.isdigit() for ch in token) for token in hits)
        return len(hits) >= 2 and has_model_token

    return len(hits) >= 2


def _is_preferred_commons_filename(device_name: str, filename: str) -> bool:
    normalized = _normalize_text(filename)
    bad_markers = (
        'logo', 'icon', 'wordmark', 'screenshot', 'box',
        'wallpaper', 'mockup', 'cad', 'schematic'
    )
    if any(marker in normalized for marker in bad_markers):
        return False
    return _is_reasonable_image_match(device_name, filename)


def _extract_img_src_from_tag(tag_html: str) -> Optional[str]:
    match = re.search(r'<img[^>]+src=(?:"([^"]+)"|\'([^\']+)\'|([^\s>]+))', tag_html, re.I)
    if not match:
        return None
    return (match.group(1) or match.group(2) or match.group(3) or '').strip()


def _normalize_external_url(url: str) -> str:
    if url.startswith('//'):
        return f'https:{url}'
    if url.startswith('/'):
        return f'https://www.gsmarena.com{url}'
    if url.startswith('http'):
        return url
    return f'https://www.gsmarena.com/{url.lstrip("./")}'


def _score_gsmarena_candidate(device_name: str, label: str, href: str, img_url: str) -> int:
    tokens = _tokens(device_name)
    if not tokens:
        return 0

    haystack = _normalize_text(f'{label} {href} {img_url}')
    score = 0
    for token in tokens:
        if token in haystack:
            score += 2
    if any(ch.isdigit() for ch in ''.join(tokens)):
        if any(token in haystack and any(ch.isdigit() for ch in token) for token in tokens):
            score += 3
    if 'bigpic' in haystack:
        score += 2
    return score


def _thumbnail_from_gsmarena(device_name: str) -> Optional[str]:
    best_score = -1
    best_image = None

    for query in _build_gsmarena_queries(device_name):
        params = {
            'sQuickSearch': 'yes',
            'sName': query,
        }

        try:
            resp = _http_get(_GSMARENA_URL, params=params, headers=_GSMARENA_HEADERS, timeout=15, retries=2)
            text = resp.text
        except Exception:
            logger.exception('GSMArena search failed for %s', query)
            continue

        makers_match = re.search(r'<div[^>]+class="makers"[^>]*>\s*<ul>(.*?)</ul>', text, re.S | re.I)
        if not makers_match:
            continue

        for li_html in re.findall(r'<li>(.*?)</li>', makers_match.group(1), re.S | re.I):
            href_match = re.search(r'<a\s+href="([^"]+\.php)"', li_html, re.I)
            if not href_match:
                continue

            img_src = _extract_img_src_from_tag(li_html)
            if not img_src:
                continue

            href = href_match.group(1)
            normalized_img = _normalize_external_url(img_src)

            label_match = re.search(r'<span>(.*?)</span>', li_html, re.S | re.I)
            label = re.sub(r'<[^>]+>', ' ', label_match.group(1)).strip() if label_match else href.replace('.php', '').replace('_', ' ')

            score = _score_gsmarena_candidate(query, label, href, normalized_img)
            if score > best_score and _is_reasonable_image_match(query, normalized_img):
                best_score = score
                best_image = normalized_img

    return best_image


def _thumbnail_from_commons_files(device_name: str) -> Optional[str]:
    base_name = device_name.split('(')[0].strip()
    queries = [
        f'"{base_name}" smartphone front',
        f'"{base_name}" phone front',
        f'"{base_name}" smartphone',
        f'"{base_name}" phone',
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
            'iiurlwidth': 900,
        }
        try:
            resp = _http_get(_COMMONS_API_URL, params=params, headers=_WIKI_HEADERS, timeout=12, retries=2)
            pages = resp.json().get('query', {}).get('pages', {})

            ranked = sorted(
                pages.values(),
                key=lambda p: p.get('index', 10_000),
            )
            for page in ranked:
                title = page.get('title', '')
                if not _is_preferred_commons_filename(device_name, title):
                    continue

                infos = page.get('imageinfo') or []
                if not infos:
                    continue
                image_url = infos[0].get('thumburl') or infos[0].get('url')
                if image_url and image_url.startswith('http') and _is_reasonable_image_match(device_name, image_url):
                    return image_url
        except Exception:
            logger.exception('Commons file search failed for %s', query)

    return None


def _thumbnail_from_wikipedia_titles(device_name: str) -> Optional[str]:
    base_name = device_name.split('(')[0].strip()
    candidates = [
        base_name,
        f'{base_name} smartphone',
        f'{base_name} phone',
        f'{base_name} mobile phone',
    ]

    for title in candidates:
        try:
            source, resolved_title = _thumbnail_from_titles(title)
            if (
                source
                and resolved_title
                and _is_reasonable_title_match(device_name, resolved_title)
                and _is_reasonable_image_match(device_name, source)
            ):
                return source
        except Exception:
            logger.exception('Wikipedia title lookup failed for %s', title)

    return None


def get_device_image_url(device_name: str) -> Optional[str]:
    """
    Fetch a representative device image URL using multiple sources.
    Source order: GSMArena -> Wikimedia Commons -> Wikipedia.
    Returns an HTTPS URL or None when no image is found.
    """
    if not device_name:
        return None

    gsmarena_image = _thumbnail_from_gsmarena(device_name)
    if gsmarena_image:
        return gsmarena_image

    for query in _build_gsmarena_queries(device_name):
        commons_image = _thumbnail_from_commons_files(query)
        if commons_image:
            return commons_image

    for query in _build_gsmarena_queries(device_name):
        wikipedia_image = _thumbnail_from_wikipedia_titles(query)
        if wikipedia_image:
            return wikipedia_image

    return None


def resolve_device_image(device_name: str) -> tuple[Optional[str], bool]:
    """
    (image URL, approximate?). Tries the name as typed (unless Arabic: that matches unrelated pages), then the official
    English name the AI recognises, then close alternatives (marked approximate: same family, maybe another generation).
    """
    from apps.core.imagenames import canonical_names, has_arabic
    if not has_arabic(device_name):
        url = get_device_image_url(device_name)
        if url:
            return url, False
    names = canonical_names(device_name, 'phone')
    if names['name']:
        url = get_device_image_url(names['name'])
        if url:
            return url, False
    for alt in names['fallbacks']:
        url = get_device_image_url(alt)
        if url:
            return url, True
    return None, False


def compare_devices(device_a: str, device_b: str, output_lang: str = 'ar') -> dict:
    """
    Compare two devices using DeepSeek.
    Returns {'ok': True, 'content': str} or {'ok': False, 'error': str}.
    """
    if output_lang == 'ar':
        lang_instruction = 'اكتب المقارنة كاملةً باللغة العربية. لا تكتب أي كلمة بالإنجليزية، بما في ذلك عناوين الأقسام.'
        h = {
            'specs':   '## المواصفات التقنية',
            'pros':    '## المميزات والعيوب',
            'perf':    '## الأداء',
            'cam':     '## الكاميرا',
            'bat':     '## البطارية',
            'price':   '## السعر والقيمة',
            'verdict': '## الحكم النهائي',
        }
    else:
        lang_instruction = 'Write the full comparison in English.'
        h = {
            'specs':   '## Technical Specs',
            'pros':    '## Pros & Cons',
            'perf':    '## Performance',
            'cam':     '## Camera',
            'bat':     '## Battery',
            'price':   '## Price & Value',
            'verdict': '## Final Verdict',
        }

    system_prompt = f"""You are an expert technology reviewer specializing in smartphones and consumer electronics.
{lang_instruction}
Be concise and direct. Use these exact section headers:

{h['specs']}
Side-by-side table: Processor, RAM, Storage, Display, Camera, Battery, OS.

{h['pros']}
3 strengths and 2 weaknesses per device.

{h['perf']}
2-3 sentences on real-world speed, gaming, multitasking.

{h['cam']}
2-3 sentences on photo/video quality and low-light.

{h['bat']}
1-2 sentences on battery life and charging speed.

{h['price']}
1-2 sentences on value for money.

{h['verdict']}
Pick a clear winner. State who each device suits best. Be decisive."""

    result = llm.chat(system_prompt, f'Compare: {device_a} vs {device_b}', temperature=0.4, max_tokens=2000, timeout=_TIMEOUT)
    if result['ok']:
        return {'ok': True, 'content': result['content']}
    return {'ok': False, 'error': result['error']}
