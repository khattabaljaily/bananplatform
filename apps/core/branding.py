"""The look of the platform: Banan's mark, navy and gold colours, icons, sign-in texts and PDF footer (files under static/img/brand/banan/)."""
from types import SimpleNamespace

_BANAN_DIR = 'img/brand/banan/'
_BANAN = dict(
    key='banan',
    logo_dark=_BANAN_DIR + 'mark.png', logo_white=_BANAN_DIR + 'mark-white.png',
    logo_color=_BANAN_DIR + 'mark.png', logo_gold=_BANAN_DIR + 'mark-white.png',
    favicon=_BANAN_DIR + 'favicon.png', apple_touch=_BANAN_DIR + 'apple-touch-180.png',
    icon_192=_BANAN_DIR + 'icon-192.png', icon_512=_BANAN_DIR + 'icon-512.png', icon_maskable=_BANAN_DIR + 'icon-maskable-512.png',
    theme_color='#132539',
    # Banan's navy and gold, over the same variables the whole interface already reads
    css=(':root{--primary:#3f6ea8;--primary-dark:#2c5586;--secondary:#fba51a}'
         '[data-theme="light"]{--primary:#132539;--primary-dark:#0b1826;--secondary:#e08e00}'
         '[data-theme="light"] .auth-showcase{background:linear-gradient(145deg,#1d3a5a 0%,#132539 55%,#0b1826 100%)!important}'
         '.auth-showcase::before{background:rgba(251,165,26,.14)!important}'
         # dark mode: black with the gold glow, no blue in the backgrounds
         'html:not([data-theme="light"]) .auth-showcase{background:linear-gradient(145deg,#1d1d1d 0%,#111 55%,#0a0a0a 100%)!important}'
         'html:not([data-theme="light"]) .auth-showcase::after{background:rgba(251,165,26,.10)!important}'),
    pdf_footer='Created on bananplatform.com', site='https://bananplatform.com',
    showcase={
        'ar': dict(kicker='مساحة عمل ذكية متكاملة', title='أنجز أعمالك بذكاء وبجهد أقل',
                   subtitle='منصة عصرية للكتابة والتحليل والترجمة والمقارنة وسير عمل المستندات، من بنان لتقنية المعلومات. ابدأ أي أداة فوراً.'),
        'en': dict(kicker='Unified AI Workspace', title='Get more done, with less effort',
                   subtitle='A modern hub for writing, analysis, translation, comparison and document workflows, by Banan for Information '
                            'Technology. Start any tool instantly.'),
    },
    manifest={'ar': ('منصة بنان', 'بنان'), 'en': ('Banan Platform', 'Banan')},
)



def for_operator(operator_key: str = 'banan', lang: str = 'en') -> SimpleNamespace:
    """The brand as plain attributes in one language (the key is kept for the callers; there is one brand)."""
    data = dict(_BANAN)
    lang = 'ar' if (lang or 'en').split('-')[0].lower() in ('ar', 'fa') else 'en'
    data['showcase'] = data['showcase'][lang]
    data['manifest'] = data['manifest'][lang]
    data['own'] = True
    return SimpleNamespace(**data)


def document_brand(user, lang: str = 'en') -> dict:
    """What a printed document (PDF/Word) says about the platform: {'brand_name', 'brand_own'} for the operator that serves `user`.
    `brand_own` is False for the Enjaz look, whose templates keep their own (translated) wording."""
    from apps.accounts import operators
    brand = for_operator(operators.of_user(user).key, lang)
    return {'brand_name': (brand.manifest or ('', ''))[0], 'brand_own': brand.own}
