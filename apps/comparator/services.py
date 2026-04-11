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

    system_prompt = f"""You are an expert technology reviewer with deep knowledge of smartphones and consumer electronics.
{lang_instruction}
Your response MUST follow this exact structure with these section headers:

## المواصفات التقنية | Technical Specs
A side-by-side comparison table of: Processor, RAM, Storage, Display, Camera, Battery, OS.

## المميزات | Pros & Cons
For each device: 3-4 key strengths and 2-3 weaknesses.

## الأداء | Performance
Brief comparison of real-world performance: speed, gaming, multitasking.

## الكاميرا | Camera
Compare photo/video quality, features, low-light.

## البطارية | Battery
Compare battery life, charging speed.

## السعر والقيمة | Price & Value
Which offers better value for money and for whom.

## الحكم النهائي | Final Verdict
A clear recommendation: which is better overall, and which is better for specific use cases.
Be direct and decisive — do not say "both are good". Pick a winner."""

    payload = {
        'model': _MODEL,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user',   'content': f'Compare: {device_a} vs {device_b}'},
        ],
        'temperature': 0.4,
        'max_tokens':  2500,
    }

    try:
        resp = requests.post(_API_URL, json=payload, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
        content = resp.json()['choices'][0]['message']['content'].strip()
        return {'ok': True, 'content': content}
    except Exception as exc:
        logger.exception('DeepSeek compare_devices failed')
        return {'ok': False, 'error': str(exc)}
