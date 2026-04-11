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
    lang_instruction = (
        'اكتب المقارنة باللغة العربية.'
        if output_lang == 'ar'
        else 'Write the comparison in English.'
    )

    system_prompt = f"""You are an expert technology reviewer specializing in smartphones and consumer electronics.
{lang_instruction}
Be concise and direct. Use these exact section headers:

## المواصفات التقنية | Technical Specs
Side-by-side table: Processor, RAM, Storage, Display, Camera, Battery, OS.

## المميزات | Pros & Cons
3 strengths and 2 weaknesses per device.

## الأداء | Performance
2-3 sentences on real-world speed, gaming, multitasking.

## الكاميرа | Camera
2-3 sentences on photo/video quality and low-light.

## البطارية | Battery
1-2 sentences on battery life and charging speed.

## السعر والقيمة | Price & Value
1-2 sentences on value for money.

## الحكم النهائي | Final Verdict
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
