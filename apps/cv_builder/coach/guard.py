"""
Anti-hallucination guard for AI-written resume text.

A bullet may only contain numbers that appear in the facts the user gave us (their existing
text, their answers, the job's own dates). Bullets with any other number are dropped.
"""
import re

_ARABIC_INDIC = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
_NUMBER = re.compile(r'\d+(?:[.,]\d+)*')


def numbers_in(text: str) -> set[str]:
    """All numbers in `text`, normalised (Arabic-Indic digits → ASCII, thousands separators removed)."""
    found = set()
    for m in _NUMBER.findall((text or '').translate(_ARABIC_INDIC)):
        found.add(m.replace(',', '').rstrip('.'))
    return found


def split_bullets(text: str) -> list[str]:
    lines = [re.sub(r'^\s*[•\-–*·]+\s*', '', l).strip() for l in (text or '').splitlines()]
    return [l for l in lines if l]


def filter_unsupported(bullets: list[str], facts: str) -> tuple[list[str], list[str]]:
    """Return (kept, dropped): bullets whose every number is supported by `facts` are kept."""
    allowed = numbers_in(facts)
    kept, dropped = [], []
    for b in bullets:
        (kept if numbers_in(b) <= allowed else dropped).append(b)
    return kept, dropped
