"""
The languages a service can write its output in: the site's own languages (settings.LANGUAGES).
Jobs store the code; AI prompts use the English name, pages and PDFs the reading direction.
"""
from django.conf import settings
from django.utils import translation

CHOICES = settings.LANGUAGES                 # (code, native name), the same list as the language menu
CODES = frozenset(code for code, __ in CHOICES)
MAX_LENGTH = 10                              # room for codes such as 'zh-hans'


def supported(code: str, default: str = 'en') -> str:
    """`code` when the platform writes in it, else `default` (e.g. a request's language that has no output)."""
    return code if code in CODES else default


def english_name(code: str) -> str:
    """The language's English name for AI instructions: 'Arabic', 'Simplified Chinese', 'Persian'…"""
    return translation.get_language_info(code)['name']


def is_rtl(code: str) -> bool:
    return code in CODES and translation.get_language_info(code)['bidi']


def direction(code: str) -> str:
    return 'rtl' if is_rtl(code) else 'ltr'


def text_in(code: str, message: str) -> str:
    """A fixed platform string (a msgid from locale/) in the output's language rather than the visitor's."""
    with translation.override(code):
        return translation.gettext(message)
