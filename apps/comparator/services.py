"""
Phone / Device Comparator — AI service via DeepSeek.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_API_URL = settings.DEEPSEEK_API_URL
_MODEL   = settings.DEEPSEEK_MODEL
_HEADERS = {
    'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}',
    'Content-Type':  'application/json',
}
_TIMEOUT = 60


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

    payload = {
        'model': _MODEL,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user',   'content': f'Compare: {device_a} vs {device_b}'},
        ],
        'temperature': 0.4,
        'max_tokens':  2000,
    }

    try:
        resp = requests.post(_API_URL, json=payload, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
        content = resp.json()['choices'][0]['message']['content'].strip()
        return {'ok': True, 'content': content}
    except Exception as exc:
        logger.exception('DeepSeek compare_devices failed')
        return {'ok': False, 'error': str(exc)}
