"""
Merge the data extracted from several documents into one resume draft.

Every item keeps `_sources` (SourceDocument ids it came from). When two documents describe the
same item differently, the first (highest priority) value wins and the disagreement is reported
in `conflicts` so the user can choose on the review screen. Nothing is invented: missing dates stay
empty and are flagged (`_flags`), never defaulted.
"""
import re

PERSONAL_FIELDS = ['full_name', 'headline', 'summary', 'email', 'phone', 'location', 'website']

# section -> (identity key fields, fields that may conflict)
SECTIONS = {
    'experiences':    (('company', 'position'), ('start_date', 'end_date', 'location')),
    'educations':     (('institution', 'degree'), ('start_date', 'end_date', 'grade', 'field')),
    'certifications': (('name',), ('issue_date', 'issuer')),
    'projects':       (('name',), ('start_date', 'end_date')),
    'skills':         (('name',), ()),
    'languages':      (('name',), ('level',)),
    'social_links':   (('url',), ()),
}
DOC_PRIORITY = {'cv': 0, 'linkedin': 1, 'voice': 2, 'academic': 3, 'course': 4, 'other': 5, 'unknown': 6}
DATE_FIELDS = {'start_date', 'end_date', 'issue_date', 'expiry_date'}

# Degree wording varies between documents ("BA" vs "Bachelor of Business Administration"),
# so education items are matched on institution + degree *level*.
_DEGREE_LEVELS = (
    ('phd', ('phd', 'ph d', 'doctorate', 'doctoral', 'دكتوراه', 'دكتوراة')),
    ('master', ('master', 'msc', 'm sc', 'mba', 'ma', 'm a', 'ماجستير')),
    ('bachelor', ('bachelor', 'bsc', 'b sc', 'ba', 'b a', 'beng', 'b eng', 'bba', 'بكالوريوس', 'ليسانس')),
    ('diploma', ('diploma', 'associate', 'دبلوم')),
    ('secondary', ('high school', 'secondary', 'ثانوية', 'الثانوية')),
)


def degree_level(text) -> str:
    padded = f' {norm_text(text)} '
    for level, words in _DEGREE_LEVELS:
        if any(f' {w} ' in padded or (len(w) > 3 and w in padded) for w in words):
            return level
    return ''


def norm_text(value) -> str:
    return re.sub(r'[\W_]+', ' ', str(value or '').lower(), flags=re.UNICODE).strip()


def norm_date(value) -> tuple[str | None, bool]:
    """Return ('YYYY-MM', approximate?) or (None, False). Accepts YYYY, YYYY-MM, YYYY-MM-DD."""
    if not value or str(value).strip().lower() in ('null', 'none', 'present', 'current', 'now'):
        return None, False
    m = re.match(r'^\s*(\d{4})(?:-(\d{1,2}))?', str(value))
    if not m:
        return None, False
    year, month = int(m.group(1)), m.group(2)
    if not 1900 <= year <= 2100:
        return None, False
    if month and 1 <= int(month) <= 12:
        return f'{year:04d}-{int(month):02d}', False
    return f'{year:04d}-01', True


def _clean_item(section: str, item: dict, doc_id: int) -> dict:
    out = {k: (v.strip() if isinstance(v, str) else v) for k, v in item.items() if not k.startswith('_')}
    flags = []
    for f in DATE_FIELDS & out.keys():
        val, approx = norm_date(out[f])
        out[f] = val
        if approx:
            flags.append(f'approx_{f}')
    out['_sources'] = [doc_id]
    out['_flags'] = flags
    return out


def _key(section: str, item: dict) -> tuple:
    if section == 'educations':
        level = degree_level(item.get('degree'))
        return (norm_text(item.get('institution')), level or norm_text(item.get('degree')))
    return tuple(norm_text(item.get(k)) for k in SECTIONS[section][0])


def _merge_item(section: str, base: dict, other: dict, index: int, conflicts: list):
    for field in set(other) - {'_sources', '_flags'}:
        new, old = other.get(field), base.get(field)
        if new in (None, '', []):
            continue
        if old in (None, '', []):
            base[field] = new
            for flag in ('approx_' + field, 'missing_' + field):
                if flag in other['_flags'] and flag not in base['_flags']:
                    base['_flags'].append(flag)
            continue
        if field in DATE_FIELDS and str(old)[:4] == str(new)[:4]:
            # Same year: a precise date beats a year-only guess, so this is not a real conflict.
            old_approx, new_approx = f'approx_{field}' in base['_flags'], f'approx_{field}' in other['_flags']
            if old_approx and not new_approx:
                base[field] = new
                base['_flags'] = [f for f in base['_flags'] if f != f'approx_{field}']
                continue
            if new_approx and not old_approx:
                continue
        if field in SECTIONS[section][1] and norm_text(old) != norm_text(new):
            conflicts.append({
                'section': section, 'index': index, 'field': field,
                'options': [
                    {'value': old, 'sources': list(base['_sources'])},
                    {'value': new, 'sources': list(other['_sources'])},
                ],
            })
        elif field in ('description', 'degree') and len(str(new)) > len(str(old)):
            base[field] = new
    base['_sources'] = sorted(set(base['_sources']) | set(other['_sources']))
    base['_flags'] = sorted(set(base['_flags']))


def merge_documents(docs: list[dict]) -> dict:
    """
    docs: [{'id': int, 'doc_type': str, 'data': dict}] (passport docs carry data={'identity': {...}}).
    Returns {'title', 'target_job_title', 'personal', <sections>, 'conflicts', 'identity'}.
    """
    ordered = sorted(docs, key=lambda d: DOC_PRIORITY.get(d['doc_type'], 9))
    merged = {s: [] for s in SECTIONS}
    index = {s: {} for s in SECTIONS}
    personal, personal_src = {}, {}
    conflicts, identity = [], None
    title = target = ''

    for doc in ordered:
        data = doc.get('data') or {}
        if doc['doc_type'] == 'passport':
            identity = (data.get('identity') or None)
            continue
        if doc['doc_type'] in ('cv', 'linkedin', 'voice'):  # a certificate's heading is not the resume's title
            title = title or (data.get('title') or '')
            target = target or (data.get('target_job_title') or '')
        for f in PERSONAL_FIELDS:
            val = ((data.get('personal') or {}).get(f) or '').strip()
            if not val:
                continue
            if f not in personal:
                personal[f], personal_src[f] = val, [doc['id']]
            elif norm_text(personal[f]) != norm_text(val) and f not in ('summary', 'headline'):
                conflicts.append({
                    'section': 'personal', 'index': 0, 'field': f,
                    'options': [{'value': personal[f], 'sources': personal_src[f]},
                                {'value': val, 'sources': [doc['id']]}],
                })
        for section in SECTIONS:
            for raw in data.get(section) or []:
                if not isinstance(raw, dict):
                    continue
                item = _clean_item(section, raw, doc['id'])
                key = _key(section, item)
                if not any(key):
                    continue
                if key in index[section]:
                    i = index[section][key]
                    _merge_item(section, merged[section][i], item, i, conflicts)
                else:
                    index[section][key] = len(merged[section])
                    merged[section].append(item)

    if identity and identity.get('full_name'):
        pname = identity['full_name']
        if not personal.get('full_name'):
            personal['full_name'], personal_src['full_name'] = pname, [d['id'] for d in docs if d['doc_type'] == 'passport']
        elif norm_text(personal['full_name']) != norm_text(pname):
            conflicts.append({
                'section': 'personal', 'index': 0, 'field': 'full_name',
                'options': [{'value': personal['full_name'], 'sources': personal_src['full_name']},
                            {'value': pname, 'sources': [d['id'] for d in docs if d['doc_type'] == 'passport'],
                             'note': 'passport'}],
            })

    for edu in merged['educations']:
        # "Bachelor of Business Administration" already says the field; don't show it twice.
        if edu.get('field') and norm_text(edu['field']) in norm_text(edu.get('degree')):
            edu['field'] = ''

    for item in merged['experiences'] + merged['educations'] + merged['certifications']:
        date_field = 'issue_date' if 'issue_date' in item or 'issuer' in item else 'start_date'
        flags = {f for f in item['_flags'] if f != f'missing_{date_field}'}
        if not item.get(date_field):
            flags.add(f'missing_{date_field}')
        item['_flags'] = sorted(flags)

    return {
        'title': title, 'target_job_title': target,
        'personal': personal, 'personal_sources': personal_src,
        **merged, 'conflicts': conflicts, 'identity': identity,
    }
