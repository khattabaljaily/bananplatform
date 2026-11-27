"""The look of the platform for the operator that serves the request: logos, icons, colours and the sign-in texts.

Enjaz/JOVIA keeps the original look (the defaults below are the files the templates always used). Banan's edition has its own
identity (the Banan mark, navy and gold): nothing of Enjaz's logo, name or slogan shows on its domain. To add an edition, add an
entry to BRANDS keyed by the operator's key in the enjaz-operators register, put its files under static/img/brand/<key>/.
"""
from types import SimpleNamespace

_ENJAZ = dict(
    key='enjaz',
    logo_dark='img/logo/logo-161616.png', logo_white='img/logo/logo-ffffff.png',
    logo_color='img/logo/logo-6547bd.png', logo_gold='img/logo/logo-cba03e.png',
    favicon='img/logo/logo-6547bd.png', apple_touch='img/pwa/apple-touch-180.png',
    icon_192='img/pwa/icon-192.png', icon_512='img/pwa/icon-512.png', icon_maskable='img/pwa/icon-maskable-512.png',
    theme_color='#6c3fc5', css='', showcase=None, pdf_footer='Created on enjazplatform.com', site='https://enjazplatform.com',
)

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
         '.auth-showcase{background:linear-gradient(145deg,#1d3a5a 0%,#132539 55%,#0b1826 100%)!important}'
         '.auth-showcase::before{background:rgba(251,165,26,.14)!important}'),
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

BRANDS = {'banan': _BANAN}


def for_operator(operator_key: str, lang: str = 'en') -> SimpleNamespace:
    """The brand of an operator as plain attributes (the Enjaz look when the operator has none of its own)."""
    data = dict(BRANDS.get(operator_key) or _ENJAZ)
    lang = 'ar' if (lang or 'en').split('-')[0].lower() in ('ar', 'fa') else 'en'
    showcase = data.get('showcase')
    data['showcase'] = showcase.get(lang) if showcase else None
    manifest = data.get('manifest')
    data['manifest'] = manifest.get(lang) if manifest else None
    data['own'] = operator_key in BRANDS
    return SimpleNamespace(**data)


def document_brand(user, lang: str = 'en') -> dict:
    """What a printed document (PDF/Word) says about the platform: {'brand_name', 'brand_own'} for the operator that serves `user`.
    `brand_own` is False for the Enjaz look, whose templates keep their own (translated) wording."""
    from apps.accounts import operators
    brand = for_operator(operators.of_user(user).key, lang)
    return {'brand_name': (brand.manifest or ('', ''))[0], 'brand_own': brand.own}
