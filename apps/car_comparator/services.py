import logging

from apps.core import languages
from apps.credits import llm

logger = logging.getLogger(__name__)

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
        lang_instruction = ('Write the full comparison in English.' if output_lang == 'en' else
                            f'Write the full comparison in {languages.english_name(output_lang)}, including the section headers: '
                            f'translate the headers below into {languages.english_name(output_lang)} and never write them in English.')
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
