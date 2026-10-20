"""
Parametric resume design (used by the 'smart' template, pdf_templates/engine.html).

There are no free-form AI-generated layouts: a design is a combination of *whitelisted* options
(palette, font, layout, header, heading and skills style, photo shape, density). Every combination
is professional by construction (curated, contrast-checked palettes), so variety never costs quality.

Designs are chosen automatically from the person's profession and a stable per-resume seed
(free, deterministic), can be reshuffled for free, or picked by the AI (a small paid action).
"""
import random
import re

DEFAULT_SMART_SLUG = 'smart'

# primary: headings/band (dark enough for white text), accent: highlights, tint: soft backgrounds
PALETTES = {
    'ink':        {'primary': '#111827', 'accent': '#2563eb', 'tint': '#f3f4f6', 'soft': '#d1d5db'},
    'ocean':      {'primary': '#0c4a6e', 'accent': '#0284c7', 'tint': '#f0f9ff', 'soft': '#bae6fd'},
    'forest':     {'primary': '#14532d', 'accent': '#16a34a', 'tint': '#f0fdf4', 'soft': '#bbf7d0'},
    'plum':       {'primary': '#581c87', 'accent': '#9333ea', 'tint': '#faf5ff', 'soft': '#e9d5ff'},
    'terracotta': {'primary': '#7c2d12', 'accent': '#ea580c', 'tint': '#fff7ed', 'soft': '#fed7aa'},
    'slate':      {'primary': '#334155', 'accent': '#0d9488', 'tint': '#f1f5f9', 'soft': '#cbd5e1'},
    'navy':       {'primary': '#1e3a8a', 'accent': '#3b82f6', 'tint': '#eff6ff', 'soft': '#bfdbfe'},
    'crimson':    {'primary': '#7f1d1d', 'accent': '#dc2626', 'tint': '#fef2f2', 'soft': '#fecaca'},
    'sand':       {'primary': '#713f12', 'accent': '#ca8a04', 'tint': '#fefce8', 'soft': '#fde68a'},
    'teal':       {'primary': '#115e59', 'accent': '#14b8a6', 'tint': '#f0fdfa', 'soft': '#99f6e4'},
    'rose':       {'primary': '#831843', 'accent': '#db2777', 'tint': '#fdf2f8', 'soft': '#fbcfe8'},
    'graphite':   {'primary': '#27272a', 'accent': '#71717a', 'tint': '#fafafa', 'soft': '#d4d4d8'},
}
TEXT_COLOR = '#1f2937'
MUTED_COLOR = '#5b6472'

# font key -> CSS family (bundled in static/fonts; all cover Arabic + Latin)
FONTS = {'sans': 'Cairo', 'geo': 'Tajawal', 'serif': 'Amiri'}

OPTIONS = {
    'palette': tuple(PALETTES),
    'font': tuple(FONTS),
    'layout': ('sidebar-start', 'sidebar-end', 'single'),   # start/end = left/right in English, mirrored in Arabic
    'header': ('band', 'plain', 'centered', 'boxed'),
    'headings': ('underline', 'caps', 'pill', 'bar'),
    'skills': ('chips', 'dots', 'bars', 'plain'),
    'photo': ('circle', 'rounded', 'none'),
    'density': ('airy', 'normal', 'compact', 'tight'),
}
DEFAULTS = {
    'palette': 'ocean', 'font': 'sans', 'layout': 'sidebar-start', 'header': 'band',
    'headings': 'caps', 'skills': 'chips', 'photo': 'circle', 'density': 'normal',
}
DENSITY_ORDER = ('normal', 'compact', 'tight')   # tried in this order to fit one page

# profession category -> options that look right for it (shuffle stays inside these)
CATEGORIES = {
    'tech': {
        'keywords': ('software', 'developer', 'programmer', 'engineer', 'devops', 'data', 'it ', 'cyber', 'network',
                     'مبرمج', 'مطور', 'تقني', 'بيانات', 'برمجة', 'شبكات', 'أمن المعلومات', 'نظم'),
        'palette': ('ocean', 'slate', 'ink', 'teal', 'navy'), 'font': ('sans', 'geo'),
        'layout': ('sidebar-start', 'single', 'sidebar-end'), 'header': ('band', 'plain'),
        'headings': ('caps', 'bar', 'underline'), 'skills': ('chips', 'bars'),
    },
    'creative': {
        'keywords': ('design', 'creative', 'marketing', 'brand', 'media', 'content', 'art', 'photograph', 'video',
                     'تصميم', 'مصمم', 'تسويق', 'إعلام', 'محتوى', 'فني', 'تصوير', 'إبداع'),
        'palette': ('plum', 'terracotta', 'rose', 'teal', 'crimson'), 'font': ('geo', 'sans'),
        'layout': ('sidebar-start', 'sidebar-end'), 'header': ('band', 'boxed', 'centered'),
        'headings': ('pill', 'bar'), 'skills': ('dots', 'chips'),
    },
    'professional': {
        'keywords': ('lawyer', 'legal', 'attorney', 'account', 'audit', 'financ', 'bank', 'tax', 'consult', 'advis',
                     'محام', 'قانون', 'محاسب', 'مالي', 'مصرف', 'بنك', 'مراجع', 'استشار'),
        'palette': ('navy', 'ink', 'graphite', 'forest', 'crimson'), 'font': ('serif', 'sans'),
        'layout': ('single',), 'header': ('plain', 'centered'),
        'headings': ('underline', 'caps'), 'skills': ('plain', 'chips'),
    },
    'health': {
        'keywords': ('doctor', 'nurse', 'medical', 'health', 'pharmac', 'dental', 'clinic', 'therap',
                     'طبيب', 'طبيبة', 'تمريض', 'ممرض', 'صحة', 'صيدل', 'أسنان', 'علاج'),
        'palette': ('teal', 'ocean', 'forest'), 'font': ('sans', 'geo'),
        'layout': ('single', 'sidebar-start'), 'header': ('plain', 'boxed'),
        'headings': ('underline', 'bar'), 'skills': ('chips', 'plain'),
    },
    'education': {
        'keywords': ('teacher', 'professor', 'lecturer', 'academic', 'research', 'tutor', 'education', 'school',
                     'معلم', 'معلمة', 'مدرس', 'أستاذ', 'محاضر', 'باحث', 'تعليم', 'أكاديم'),
        'palette': ('forest', 'navy', 'plum'), 'font': ('serif', 'sans'),
        'layout': ('single',), 'header': ('centered', 'plain'),
        'headings': ('underline', 'caps'), 'skills': ('plain', 'chips'),
    },
    'business': {
        'keywords': ('manager', 'sales', 'business', 'executive', 'director', 'hr ', 'human resources', 'admin',
                     'operations', 'procurement', 'مدير', 'مديرة', 'مبيعات', 'أعمال', 'تنفيذي', 'موارد بشرية',
                     'إداري', 'مشتريات', 'عمليات'),
        'palette': ('navy', 'crimson', 'slate', 'sand', 'ink'), 'font': ('sans', 'geo'),
        'layout': ('sidebar-start', 'single'), 'header': ('band', 'plain'),
        'headings': ('bar', 'underline', 'pill'), 'skills': ('chips', 'dots'),
    },
    'engineering': {
        'keywords': ('civil', 'mechanic', 'electric', 'construction', 'industrial', 'architect', 'site', 'safety',
                     'مهندس', 'مهندسة', 'مدني', 'ميكانيك', 'كهرباء', 'إنشاءات', 'معماري', 'سلامة', 'مقاول'),
        'palette': ('slate', 'terracotta', 'ink', 'forest'), 'font': ('sans',),
        'layout': ('sidebar-start', 'single'), 'header': ('band', 'plain'),
        'headings': ('caps', 'bar'), 'skills': ('bars', 'chips'),
    },
}
CATEGORY_ORDER = ('creative', 'tech', 'health', 'education', 'professional', 'engineering', 'business')


def profession_category(*texts: str) -> str:
    """Pick the profession category from a job title / headline (English or Arabic). 'default' if unsure."""
    hay = ' ' + ' '.join(t for t in texts if t).lower() + ' '
    for name in CATEGORY_ORDER:
        if any(k in hay for k in CATEGORIES[name]['keywords']):
            return name
    return 'default'


def _pool(category: str, key: str) -> tuple:
    return CATEGORIES.get(category, {}).get(key) or OPTIONS[key]


def random_design(seed, category: str = 'default', keep: dict | None = None) -> dict:
    """A professional design for `category`. Same seed → same design; `keep` pins chosen fields."""
    rng = random.Random(str(seed))
    design = {k: rng.choice(_pool(category, k)) for k in ('palette', 'font', 'layout', 'header', 'headings', 'skills')}
    design['photo'] = rng.choice(('circle', 'rounded'))
    design['density'] = 'normal'
    # A sidebar needs room for the skills style to read well; single-column + bars/dots look sparse.
    if design['layout'] == 'single' and design['skills'] in ('bars',):
        design['skills'] = 'chips'
    design.update({k: v for k, v in (keep or {}).items() if k in OPTIONS and v in OPTIONS[k]})
    return design


def clean(raw) -> dict:
    """Keep only whitelisted keys/values."""
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if k in OPTIONS and v in OPTIONS[k]}


def resolve(resume, personal=None) -> dict:
    """
    The full design for a resume: its saved choices on top of an automatic, stable design
    (seeded by the resume id and chosen for its profession). Returns the template context.
    """
    category = profession_category(
        resume.target_job_title, getattr(personal, 'headline', '') if personal else '', resume.title)
    design = {**random_design(resume.pk or 0, category), **clean(getattr(resume, 'design', None))}
    # Level bars/dots are meaningless when every skill has the same (default) level.
    levels = {s.level for s in resume.skills.all()} if resume.pk else set()
    if design['skills'] in ('dots', 'bars') and len(levels) <= 1:
        design['skills'] = 'chips'
    palette = PALETTES[design['palette']]
    return {
        **design,
        'category': category,
        'colors': {**palette, 'text': TEXT_COLOR, 'muted': MUTED_COLOR},
        'font_family': FONTS[design['font']],
        'font_dir': design['font'],
    }


# ── contrast helpers (also used by tests to guarantee every palette is readable) ──
def _lum(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def parse_ai_choice(content: str) -> dict:
    """Extract a whitelisted design from an LLM JSON answer ({} if it is unusable)."""
    import json
    try:
        obj = json.loads(content[content.find('{'):content.rfind('}') + 1])
    except Exception:
        return {}
    return clean({k: (re.sub(r'\s+', '-', str(v).strip().lower()) if isinstance(v, str) else v) for k, v in obj.items()})
