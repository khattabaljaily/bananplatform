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


_MRZ_LINE = re.compile(r'[A-Z0-9<«‹]+')


def _mrz_pair_like(text: str, from_image: bool) -> bool:
    """
    Two consecutive lines shaped like a passport MRZ: ≥40 characters of only A-Z, 0-9 and '<' (no punctuation,
    no lowercase – a resume line such as "PYTHON, DJANGO…" never qualifies), the first starting with 'P', the second
    carrying many digits (document number and dates). In photos OCR often turns '<' into K/C, so for images the
    filler symbols are not required; for text files they are.
    """
    lines = [raw.strip().replace(' ', '') for raw in text.splitlines()]
    for first, second in zip(lines, lines[1:]):
        if not (len(first) >= 40 and len(second) >= 40 and _MRZ_LINE.fullmatch(first) and _MRZ_LINE.fullmatch(second)):
            continue
        if not first.startswith('P') or sum(ch.isdigit() for ch in second) < 12:
            continue
        if from_image or (first + second).count('<') >= 3:
            return True
    return False


def looks_like_passport(text: str, from_image: bool = False) -> bool:
    """
    True for a passport photo page. Text files (DOCX, PDFs with a text layer, pasted text) can only be a passport
    if they contain a real MRZ pair. For OCR text of a picture (`from_image=True`) a garbled MRZ pair, or an explicit
    passport marker in a short text, also counts.
    """
    if parse_mrz(text, lenient=from_image) or _mrz_pair_like(text, from_image):
        return True
    return from_image and len(text) < 1200 and bool(re.search(r'\bPASSPORT\b|جواز\s*سفر|\bPASSEPORT\b', text.upper()))


def _clean_tokens(part: str) -> str:
    """Drop OCR debris from a name field: single letters and tokens made only of the letters filler is misread as."""
    tokens = [t for t in part.split('<') if t and len(t) > 1 and not re.fullmatch(r'[CKEA]+', t)]
    return ' '.join(tokens)


def _repair_names(line1: str) -> str:
    """OCR often reads the '<' filler of the name line as C or K: turn long runs back into fillers."""
    head, names = line1[:5], line1[5:]
    names = re.sub(r'[CK<]{3,}', lambda m: '<' * len(m.group()), names)
    if '<<' not in names:
        names = re.sub(r'[CK]{2}', '<<', names, count=1)
    return head + names


def parse_mrz(text: str, lenient: bool = False) -> dict | None:
    """
    Parse a TD3 (passport) MRZ out of OCR text. Returns
    {'full_name', 'surname', 'given_names', 'nationality_code', 'nationality', 'birth_date', 'checks_ok'}
    or None when no MRZ pair is found.
    """
    lines = [_normalise_line(l) for l in text.splitlines()]
    lines = [l for l in lines if len(l) >= 40]
    best = None
    for i, l1 in enumerate(lines[:-1]):
        l2 = lines[i + 1]
        if not l1.startswith('P'):
            continue
        repaired = False
        if lenient:                       # OCR of a picture: mend the filler characters first
            fixed = _repair_names(l1[:44])
            repaired, l1 = fixed != l1[:44], fixed + l1[44:]
        if '<<' not in l1:                # a real name line carries its own filler (padding added below doesn't count)
            continue
        l1, l2 = l1[:44].ljust(44, '<'), l2[:44].ljust(44, '<')
        names = l1[5:].split('<<', 1)
        surname = _clean_tokens(names[0])
        given = _clean_tokens(names[1]) if len(names) > 1 else ''
        if not surname:
            continue
        nat = l2[10:13].replace('<', '')
        dob_raw, dob_digit = l2[13:19], l2[19]
        checks_ok = _valid(dob_raw, dob_digit) and _valid(l2[0:9], l2[9])
        birth = _date_from_mrz(dob_raw)
        full = ' '.join(p.capitalize() for p in f'{given} {surname}'.split())
        cand = {
            'full_name': full,
            'surname': surname.title(),
            'given_names': given.title(),
            'nationality_code': nat,
            'nationality': NATIONALITIES.get(nat, nat),
            'birth_date': birth,
            'gender': {'M': 'male', 'F': 'female'}.get(l2[20], ''),
            'checks_ok': checks_ok,
        }
        # several OCR passes may be concatenated: prefer a pair whose check digits verify, then the cleanest name
        noise = len(re.findall(r'[CK]{2,}', full.upper())) + sum(1 for w in full.split() if len(w) == 1)
        if repaired and not checks_ok:    # a mended line is only trusted when the check digits confirm the pair
            continue
        score = (checks_ok, -noise)               # ties keep the earliest candidate
        if best is None or score > best[0]:   # strictly better only
            best = (score, cand)
    return best[1] if best else None



def age_from(birth_iso: str) -> int | None:
    """Whole years since an ISO birth date, or None."""
    try:
        born = date.fromisoformat(birth_iso)
    except (TypeError, ValueError):
        return None
    today = date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))
