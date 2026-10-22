"""
Turns a Contract into a structured document shared by the preview page,
the PDF export and the Word export.

The AI writes the body (introduction + articles). The title, reference,
parties, key terms and signature block come from the contract's own data,
so they are always accurate and laid out consistently. Older contracts whose
generated text still contains its own title / party blocks / signature
section are cleaned up so nothing appears twice.
"""

import datetime
import re

from django import forms
from django.utils import translation
from django.utils.formats import date_format

from .forms import DETAILS_FORM_MAP
from .models import Contract


# ── Fixed wording, in the contract's own language ─────────────────────────
LABELS = {
    'en': {
        'reference':    'Reference',
        'date':         'Contract Date',
        'parties':      'The Parties',
        'party_a':      'First Party',
        'party_b':      'Second Party',
        'name':         'Name',
        'id':           'ID / CR No.',
        'address':      'Address',
        'key_terms':    'Key Terms',
        'terms':        'Terms and Conditions',
        'signatures':   'Signatures',
        'signature':    'Signature',
        'sign_date':    'Date',
        'page':         'Page',
        'of':           'of',
        'initials':     'Initials',
        'witness_note': 'IN WITNESS WHEREOF, the Parties have signed this Contract on the date first written above.',
    },
    'ar': {
        'reference':    'رقم المرجع',
        'date':         'تاريخ العقد',
        'parties':      'أطراف العقد',
        'party_a':      'الطرف الأول',
        'party_b':      'الطرف الثاني',
        'name':         'الاسم',
        'id':           'رقم الهوية / السجل',
        'address':      'العنوان',
        'key_terms':    'البيانات الأساسية',
        'terms':        'البنود والشروط',
        'signatures':   'التوقيعات',
        'signature':    'التوقيع',
        'sign_date':    'التاريخ',
        'page':         'صفحة',
        'of':           'من',
        'initials':     'الأحرف الأولى',
        'witness_note': 'وإثباتاً لما تقدم، وقّع الطرفان على هذا العقد في التاريخ المذكور أعلاه.',
    },
}

# Party roles where the contract type makes them unambiguous.
ROLES = {
    Contract.TYPE_REAL_ESTATE_RENT: (('Landlord', 'المؤجر'), ('Tenant', 'المستأجر')),
    Contract.TYPE_RENTAL:           (('Lessor', 'المؤجر'), ('Lessee', 'المستأجر')),
    Contract.TYPE_CAR_RENTAL:       (('Lessor', 'المؤجر'), ('Lessee', 'المستأجر')),
    Contract.TYPE_REAL_ESTATE_SALE: (('Seller', 'البائع'), ('Buyer', 'المشتري')),
    Contract.TYPE_CAR_SALE:         (('Seller', 'البائع'), ('Buyer', 'المشتري')),
    Contract.TYPE_SALE:             (('Seller', 'البائع'), ('Buyer', 'المشتري')),
    Contract.TYPE_EMPLOYMENT:       (('Employer', 'صاحب العمل'), ('Employee', 'الموظف')),
    Contract.TYPE_NDA:              (('Disclosing Party', 'الطرف المُفصِح'), ('Receiving Party', 'الطرف المتلقي')),
    Contract.TYPE_PARTNERSHIP:      (('Partner', 'الشريك'), ('Partner', 'الشريك')),
}


def party_roles(contract_type, lang):
    """(role_a, role_b) in the given language, or (None, None)."""
    pair = ROLES.get(contract_type)
    if not pair:
        return None, None
    i = 1 if lang == 'ar' else 0
    return pair[0][i], pair[1][i]


# ── Body parsing ──────────────────────────────────────────────────────────
_MD_RE        = re.compile(r'\*\*(.+?)\*\*|__(.+?)__')
_ARTICLE_EN   = re.compile(
    r'^(?:article|clause|section)\s*\(?\s*([0-9]+|[ivxlc]+)\s*\)?\s*[.:\-–—)]?\s*(.*)$', re.I)
_ARTICLE_AR   = re.compile(r'^((?:المادة|البند)\s*[^:：\-–—]{0,30}?)\s*[:：\-–—]\s*(.*)$')
_ARTICLE_AR_BARE = re.compile(r'^(?:المادة|البند)\s+\S+(?:\s+\S+)?$')
_CLAUSE_RE    = re.compile(r'^(\d{1,2}(?:\.\d{1,2})*)(?:[.)]|\.?\s)\s*(.+)$')
_ITEM_RE      = re.compile(r'^(?:\(([a-z]{1,4}|[ء-ي]{1,2}|\d{1,2})\)|([a-z]|[ء-ي])[.)])\s+(.+)$', re.I)
_BULLET_RE    = re.compile(r'^[-•●▪*]\s+(.+)$')
_FIELD_RE     = re.compile(r'^([^:：]{2,40})[:：]\s*(.*)$')
_PARTY_HEAD   = re.compile(
    r'^(?:party\s*[ab]\b.*|the\s+(?:first|second)\s+party.*|الطرف\s+(?:الأول|الاول|الثاني)(?:\s*\(.*\))?)\s*[:：]?$', re.I)
_PARTY_FIELD  = re.compile(
    r'^(?:name|id(?:\s*/\s*cr)?|cr|address|nationality|الاسم|رقم\s+الهوية.*|رقم\s+السجل.*|العنوان|الجنسية)\s*[:：]', re.I)
_SIG_START    = re.compile(
    r'^(?:(?:article|clause|section)\s*\(?\s*\d+\s*\)?\s*[.:\-–—]?\s*)?signatures?\s*:?$'
    r'|^(?:المادة|البند)[^:：]*[:：]\s*التوقيعات?$'
    r'|^التوقيعات?\s*:?$'
    r'|^in\s+witness\s+whereof'
    r'|^وإثباتا|^واثباتا|^وإثباتاً|^توقيع\s+الطرف'
    r'|^(?:signed|signature)\s+(?:by|of)\s+',
    re.I)
_FILL_LINE    = re.compile(r'(_{4,}|\.{6,}|…{3,})')
_DATE_LINE    = re.compile(r'^(?:contract\s+date|date|تاريخ\s+العقد|التاريخ)\s*[:：]', re.I)


def _clean(line):
    line = line.strip()
    line = re.sub(r'^#{1,6}\s*', '', line)
    line = _MD_RE.sub(lambda m: m.group(1) or m.group(2), line)
    return line.strip()


def _is_title(text):
    """A heading's title is short and isn't the rest of a sentence."""
    text = text.strip()
    return not text or (len(text) <= 90 and not text[0].islower() and not text.endswith(('.', '،', ',')))


def _match_article(line):
    """Return (label, title) when the line is an article heading."""
    if len(line) > 140:
        return None
    m = _ARTICLE_EN.match(line)
    if m and _is_title(m.group(2)):
        word = line.split()[0].rstrip('.:(').capitalize()
        return f'{word} {m.group(1).upper() if not m.group(1).isdigit() else m.group(1)}', m.group(2).strip()
    m = _ARTICLE_AR.match(line)
    if m and _is_title(m.group(2)):
        return m.group(1).strip(), m.group(2).strip()
    if _ARTICLE_AR_BARE.match(line):
        return line, ''
    return None


def _line_block(line):
    """Classify one body line as a block dict."""
    m = _CLAUSE_RE.match(line)
    if m:
        num = m.group(1) if '.' in m.group(1) else m.group(1) + '.'
        return {'kind': 'clause', 'num': num, 'text': m.group(2).strip()}
    m = _ITEM_RE.match(line)
    if m:
        mark = m.group(1) or m.group(2)
        return {'kind': 'item', 'num': f'({mark})', 'text': m.group(3).strip()}
    m = _BULLET_RE.match(line)
    if m:
        return {'kind': 'item', 'num': '•', 'text': m.group(1).strip()}
    m = _FIELD_RE.match(line)
    if m and m.group(2) and not m.group(1).strip().endswith(('.', '،')) and len(m.group(1).split()) <= 6:
        return {'kind': 'field', 'label': m.group(1).strip(), 'text': m.group(2).strip()}
    return {'kind': 'para', 'text': line}


def parse_body(text, contract=None):
    """
    Split generated contract text into
      {'intro': [blocks], 'articles': [{'label', 'title', 'blocks'}], 'closing': [str]}
    """
    lines = [_clean(l) for l in (text or '').splitlines()]

    # Cut the signature section; keep a witness sentence as the closing line.
    closing = []
    for i, line in enumerate(lines):
        if line and _SIG_START.match(line):
            for tail in lines[i:]:
                if (len(tail) > 60 and not _FILL_LINE.search(tail)
                        and not _PARTY_FIELD.match(tail) and not _match_article(tail)):
                    closing.append(tail)
                    break
            lines = lines[:i]
            break

    skip_heads = set()
    if contract is not None:
        with translation.override(contract.language):
            skip_heads = {contract.get_contract_type_display().strip().lower(),
                          contract.title.strip().lower()}

    intro, articles = [], []
    current = None
    in_party_block = False
    for line in lines:
        if not line:
            in_party_block = False
            continue
        if _FILL_LINE.fullmatch(line) or re.fullmatch(r'[-–—=_*]{3,}', line):
            continue

        art = _match_article(line)
        if art:
            in_party_block = False
            current = {'label': art[0], 'title': art[1], 'blocks': []}
            articles.append(current)
            continue

        if current is None:
            # Legacy content: drop the repeated title, date and party details
            # that the document header already shows.
            if not intro and line.lower() in skip_heads:
                continue
            if _DATE_LINE.match(line) and len(line) < 60:
                continue
            if _PARTY_HEAD.match(line):
                in_party_block = True
                continue
            if in_party_block and _PARTY_FIELD.match(line):
                continue
            in_party_block = False
            intro.append(_line_block(line))
        else:
            current['blocks'].append(_line_block(line))

    # An article heading without a title: promote a short first paragraph.
    for art in articles:
        if not art['title'] and art['blocks'] and art['blocks'][0]['kind'] == 'para' \
                and len(art['blocks'][0]['text']) < 70:
            art['title'] = art['blocks'].pop(0)['text']

    return {'intro': intro, 'articles': articles, 'closing': closing}


# ── Key terms from the type-specific form ─────────────────────────────────
def _format_value(value, lang):
    if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        try:
            value = datetime.date.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime.date):
        with translation.override(lang):
            return date_format(value, 'j F Y')
    return str(value)


def key_terms(contract):
    """[(label, value)] for the short (non-textarea) detail fields."""
    form_class = DETAILS_FORM_MAP.get(contract.contract_type)
    details = contract.details or {}
    if not form_class:
        return []
    rows = []
    with translation.override(contract.language):
        for name, field in form_class.base_fields.items():
            value = details.get(name)
            if value in (None, ''):
                continue
            if isinstance(field.widget, forms.Textarea) or len(str(value)) > 80:
                continue
            rows.append((str(field.label), _format_value(value, contract.language)))
    return rows


# ── Whole document ────────────────────────────────────────────────────────
def build(contract):
    lang = contract.language if contract.language in LABELS else 'en'
    L = LABELS[lang]
    role_a, role_b = party_roles(contract.contract_type, lang)
    with translation.override(lang):
        type_name = str(contract.get_contract_type_display())
    body = parse_body(contract.generated_content, contract)
    terms = key_terms(contract)
    return {
        'lang':      lang,
        'rtl':       lang == 'ar',
        'L':         L,
        'type_name': type_name,
        'title':     contract.title,
        'reference': str(contract.slug).split('-')[0].upper(),
        'date':      _format_value(contract.contract_date, lang) if contract.contract_date else '—',
        'parties': [
            {'label': L['party_a'], 'role': role_a, 'name': contract.party_a_name,
             'id': contract.party_a_id, 'address': contract.party_a_address},
            {'label': L['party_b'], 'role': role_b, 'name': contract.party_b_name,
             'id': contract.party_b_id, 'address': contract.party_b_address},
        ],
        'key_terms': terms,
        'key_term_rows': [terms[i:i + 3] + [None] * (3 - len(terms[i:i + 3])) for i in range(0, len(terms), 3)],
        'intro':     body['intro'],
        'articles':  body['articles'],
        'closing':   body['closing'] or [L['witness_note']],
    }
