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
    'midnight':   {'primary': '#0f172a', 'accent': '#0ea5e9', 'tint': '#f1f5f9', 'soft': '#bae6fd'},
    'emerald':    {'primary': '#064e3b', 'accent': '#10b981', 'tint': '#ecfdf5', 'soft': '#a7f3d0'},
    'indigo':     {'primary': '#312e81', 'accent': '#6366f1', 'tint': '#eef2ff', 'soft': '#c7d2fe'},
    'burgundy':   {'primary': '#4c0519', 'accent': '#e11d48', 'tint': '#fff1f2', 'soft': '#fecdd3'},
    'olive':      {'primary': '#365314', 'accent': '#65a30d', 'tint': '#f7fee7', 'soft': '#d9f99d'},
    'bronze':     {'primary': '#451a03', 'accent': '#d97706', 'tint': '#fffbeb', 'soft': '#fde68a'},
    'steel':      {'primary': '#1e293b', 'accent': '#64748b', 'tint': '#f8fafc', 'soft': '#cbd5e1'},
    'coral':      {'primary': '#7c2d12', 'accent': '#f43f5e', 'tint': '#fff1f2', 'soft': '#fecdd3'},
}
TEXT_COLOR = '#1f2937'
MUTED_COLOR = '#5b6472'

# font key -> CSS family (bundled in static/fonts; all cover Arabic + Latin)
FONTS = {'sans': 'Cairo', 'geo': 'Tajawal', 'serif': 'Amiri', 'plex': 'IBM Plex Sans Arabic', 'almarai': 'Almarai'}

OPTIONS = {
    'palette': tuple(PALETTES),
    'font': tuple(FONTS),
    'layout': ('sidebar-start', 'sidebar-end', 'single'),   # start/end = left/right in English, mirrored in Arabic
    'header': ('band', 'plain', 'centered', 'boxed', 'split'),
    'headings': ('underline', 'caps', 'pill', 'bar', 'dot', 'tint'),
    'skills': ('chips', 'dots', 'bars', 'plain', 'outline', 'columns'),
    'photo': ('circle', 'rounded', 'square', 'none'),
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
        'palette': ('ocean', 'slate', 'ink', 'teal', 'navy', 'midnight', 'indigo'), 'font': ('sans', 'geo', 'plex'),
        'layout': ('sidebar-start', 'single', 'sidebar-end'), 'header': ('band', 'plain', 'split'),
        'headings': ('caps', 'bar', 'underline', 'dot'), 'skills': ('chips', 'bars', 'outline'),
    },
    'creative': {
        'keywords': ('design', 'creative', 'marketing', 'brand', 'media', 'content', 'art', 'photograph', 'video',
                     'تصميم', 'مصمم', 'تسويق', 'إعلام', 'محتوى', 'فني', 'تصوير', 'إبداع'),
        'palette': ('plum', 'terracotta', 'rose', 'teal', 'crimson', 'coral', 'indigo', 'burgundy'), 'font': ('geo', 'sans', 'almarai'),
        'layout': ('sidebar-start', 'sidebar-end'), 'header': ('band', 'boxed', 'centered', 'split'),
        'headings': ('pill', 'bar', 'tint', 'dot'), 'skills': ('dots', 'chips', 'outline'),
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


HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
CUSTOM_KEYS = ('custom_primary', 'custom_accent')      # free colour pickers; validated, then made readable in resolve()


def clean(raw) -> dict:
    """Keep only whitelisted keys/values (option names, plus well-formed #rrggbb custom colours)."""
    if not isinstance(raw, dict):
        return {}
    out = {k: v for k, v in raw.items() if k in OPTIONS and v in OPTIONS[k]}
    for k in CUSTOM_KEYS:
        if isinstance(raw.get(k), str) and HEX_RE.match(raw[k]):
            out[k] = raw[k].lower()
    return out


def _rgb(hex_color: str):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb) -> str:
    return '#%02x%02x%02x' % tuple(max(0, min(255, round(v))) for v in rgb)


def mix(a: str, b: str, t: float) -> str:
    """Blend a towards b by t (0..1)."""
    return _hex([x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b))])


def readable_on_white(color: str, minimum: float) -> str:
    """Darken `color` step by step until white text on it (or it on white) reaches the contrast `minimum`."""
    for _ in range(40):
        if contrast('#ffffff', color) >= minimum:
            return color
        color = mix(color, '#000000', 0.08)
    return color


def custom_palette(primary: str | None, accent: str | None, base: dict) -> dict:
    """A palette from the user's own colours, always readable: dark enough for white text, soft tints derived."""
    p = readable_on_white(primary or base['primary'], 7)
    a = readable_on_white(accent or (base['accent'] if not primary else mix(primary, '#ffffff', 0.15)), 3)
    return {'primary': p, 'accent': a, 'tint': mix(p, '#ffffff', 0.94), 'soft': mix(p, '#ffffff', 0.78)}


def resolve(resume, personal=None) -> dict:
    """
    The full design for a resume: its saved choices on top of an automatic, stable design
    (seeded by the resume id and chosen for its profession). Returns the template context.
    """
    category = profession_category(
        resume.target_job_title, getattr(personal, 'headline', '') if personal else '', resume.title)
    saved = clean(getattr(resume, 'design', None))
    design = {**random_design(resume.pk or 0, category), **{k: v for k, v in saved.items() if k in OPTIONS}}
    # Level bars/dots are meaningless when every skill has the same level - but only the *automatic* design is
    # corrected; whatever the user picks explicitly is respected (it used to snap back to tags).
    levels = {s.level for s in resume.skills.all()} if resume.pk else set()
    if 'skills' not in saved and design['skills'] in ('dots', 'bars') and len(levels) <= 1:
        design['skills'] = 'chips'
    palette = PALETTES[design['palette']]
    custom = {k: saved[k] for k in CUSTOM_KEYS if k in saved}
    if custom:
        palette = custom_palette(custom.get('custom_primary'), custom.get('custom_accent'), palette)
    return {
        **design,
        'category': category,
        'colors': {**palette, 'text': TEXT_COLOR, 'muted': MUTED_COLOR},
        'font_family': FONTS[design['font']],
        'font_dir': design['font'],
        'custom': custom,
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
