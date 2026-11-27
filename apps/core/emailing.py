"""What the designed e-mails (apps/core/templates/emails/base_email.html) need to look like the edition that sends them: the
operator's name, colours, logo and developer, and the reading direction of the user's language. Build it in a request, pass it
to the template, and render inside `translation.override(lang)` so the translated strings follow the user's language."""
from django.templatetags.static import static
from django.utils import translation


def context(request, lang: str | None = None) -> dict:
    from enjaz_operators import web
    from apps.core import branding
    lang = (lang or translation.get_language() or 'en').split('-')[0]
    op = web.operator_of(request)
    brand = branding.for_operator(op.key, lang)
    bound = web.bind(op, lang)
    rtl = lang in ('ar', 'fa', 'he', 'ur')
    site = f'{request.scheme}://{request.get_host()}'
    ctx = {'lang': lang, 'dir': 'rtl' if rtl else 'ltr', 'align': 'right' if rtl else 'left', 'site_url': site,
           'brand_name': '', 'brand_color': '', 'brand_accent': '', 'logo_url': '', 'developer_name': '', 'developer_url': ''}
    if brand.own:
        ctx.update(brand_name=(brand.manifest or ('', ''))[0], brand_color=brand.theme_color, brand_accent='#fba51a',
                   logo_url=site + static(brand.logo_white), developer_name=bound.developer, developer_url=bound.developer_url)
    return ctx
