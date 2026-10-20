"""
Passport reading, done entirely locally (no LLM, no network).

Only the machine-readable zone (MRZ, two lines of 44 characters at the bottom of the
photo page) is parsed. We keep the holder's name, nationality and date of birth – used
to verify spelling on the CV – and deliberately drop the passport number and expiry.
"""
import re
from datetime import date

_WEIGHTS = (7, 3, 1)

# ISO-3166 alpha-3 → English country name (nationality). Falls back to the code itself.
NATIONALITIES = {
    'SDN': 'Sudanese', 'QAT': 'Qatari', 'SAU': 'Saudi', 'ARE': 'Emirati', 'KWT': 'Kuwaiti',
    'BHR': 'Bahraini', 'OMN': 'Omani', 'YEM': 'Yemeni', 'EGY': 'Egyptian', 'JOR': 'Jordanian',
    'LBN': 'Lebanese', 'SYR': 'Syrian', 'IRQ': 'Iraqi', 'PSE': 'Palestinian', 'MAR': 'Moroccan',
    'DZA': 'Algerian', 'TUN': 'Tunisian', 'LBY': 'Libyan', 'SOM': 'Somali', 'ERI': 'Eritrean',
    'ETH': 'Ethiopian', 'TUR': 'Turkish', 'IRN': 'Iranian', 'PAK': 'Pakistani', 'IND': 'Indian',
    'BGD': 'Bangladeshi', 'PHL': 'Filipino', 'IDN': 'Indonesian', 'GBR': 'British', 'USA': 'American',
    'CAN': 'Canadian', 'FRA': 'French', 'DEU': 'German',
}


def _check_digit(field: str) -> int:
    total = 0
    for i, ch in enumerate(field):
        if ch.isdigit():
            val = int(ch)
        elif ch == '<':
            val = 0
        elif 'A' <= ch <= 'Z':
            val = ord(ch) - ord('A') + 10
        else:
            return -1
        total += val * _WEIGHTS[i % 3]
    return total % 10


def _valid(field: str, digit: str) -> bool:
    return digit.isdigit() and _check_digit(field) == int(digit)


def _normalise_line(line: str) -> str:
    line = line.upper().replace(' ', '').replace('«', '<').replace('‹', '<').replace('〈', '<')
    return re.sub(r'[^A-Z0-9<]', '', line)


def _date_from_mrz(yymmdd: str) -> str | None:
    if not re.fullmatch(r'\d{6}', yymmdd):
        return None
    yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:])
    today_yy = date.today().year % 100
    # Two-digit year later than the current one must be last century (birth dates are never in the future).
    year = 1900 + yy if yy > today_yy else 2000 + yy
    try:
        return date(year, mm, dd).isoformat()
    except ValueError:
        return None


def _mrz_like(text: str) -> bool:
    """A line that looks like a passport MRZ even when OCR garbled it (filler '<' read as K/C/(...)."""
    for raw in text.splitlines():
        line = _normalise_line(raw)
        if len(line) < 30:
            continue
        if line.count('<') >= 8:
            return True
        if re.match(r'^P[<KC(]?[<KC(]?[A-Z]{3}[A-Z<KC(0-9]{25,}$', line):
            return True
    return False


def looks_like_passport(text: str) -> bool:
    """
    True for a passport photo page: an MRZ pair is present (even garbled), or the text carries an explicit
    passport marker and is short (a CV that merely lists "Passport no." is long, so it is not caught).
    """
    if parse_mrz(text) or _mrz_like(text):
        return True
    return len(text) < 1200 and bool(re.search(r'\bPASSPORT\b|جواز\s*سفر|\bPASSEPORT\b', text.upper()))


def parse_mrz(text: str) -> dict | None:
    """
    Parse a TD3 (passport) MRZ out of OCR text. Returns
    {'full_name', 'surname', 'given_names', 'nationality_code', 'nationality', 'birth_date', 'checks_ok'}
    or None when no MRZ pair is found.
    """
    lines = [_normalise_line(l) for l in text.splitlines()]
    lines = [l for l in lines if len(l) >= 40]
    for i, l1 in enumerate(lines[:-1]):
        l2 = lines[i + 1]
        if not l1.startswith('P') or '<<' not in l1:
            continue
        l1, l2 = l1[:44].ljust(44, '<'), l2[:44].ljust(44, '<')
        names = l1[5:].split('<<', 1)
        surname = names[0].replace('<', ' ').strip()
        given = names[1].replace('<', ' ').strip() if len(names) > 1 else ''
        if not surname:
            continue
        nat = l2[10:13].replace('<', '')
        dob_raw, dob_digit = l2[13:19], l2[19]
        checks_ok = _valid(dob_raw, dob_digit) and _valid(l2[0:9], l2[9])
        birth = _date_from_mrz(dob_raw)
        full = ' '.join(p.capitalize() for p in f'{given} {surname}'.split())
        return {
            'full_name': full,
            'surname': surname.title(),
            'given_names': given.title(),
            'nationality_code': nat,
            'nationality': NATIONALITIES.get(nat, nat),
            'birth_date': birth,
            'checks_ok': checks_ok,
        }
    return None
