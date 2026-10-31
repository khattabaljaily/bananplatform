"""
Phone / Device Comparator — AI service via DeepSeek.
"""
import logging

from apps.core import languages
from apps.credits import llm

logger = logging.getLogger(__name__)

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
        lang_instruction = ('Write the full comparison in English.' if output_lang == 'en' else
                            f'Write the full comparison in {languages.english_name(output_lang)}, including the section headers: '
                            f'translate the headers below into {languages.english_name(output_lang)} and never write them in English.')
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
