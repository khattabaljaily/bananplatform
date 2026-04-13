import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_API_URL = settings.DEEPSEEK_API_URL
_MODEL = settings.DEEPSEEK_MODEL
_HEADERS = {
    'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
    'Content-Type': 'application/json',
}
_TIMEOUT = 60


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

    payload = {
        'model': _MODEL,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': f'Compare these two cars: {car_a} vs {car_b}'},
        ],
        'temperature': 0.35,
        'max_tokens': 2200,
    }

    try:
        response = requests.post(_API_URL, json=payload, headers=_HEADERS, timeout=_TIMEOUT)
        response.raise_for_status()
        content = response.json()['choices'][0]['message']['content'].strip()
        return {'ok': True, 'content': content}
    except Exception as exc:
        logger.exception('DeepSeek compare_cars failed')
        return {'ok': False, 'error': str(exc)}
