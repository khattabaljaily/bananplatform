"""Validate the reviewed intake data and turn it into a Resume (with provenance)."""
import re
from datetime import date

from django.db import transaction

from ..models import (
    Certification, Education, Language, PersonalInfo, Project, Resume, SocialLink,
    Skill, SourceDocument, WorkExperience,
)

REQUIRED = {
    'experiences':    ('company', 'position', 'start_date'),
    'educations':     ('institution', 'degree', 'start_date'),
    'certifications': ('name', 'issuer', 'issue_date'),
    'projects':       ('name',),
    'skills':         ('name',),
    'languages':      ('name',),
    'social_links':   ('url',),
}
LANGUAGE_LEVELS = {'basic', 'conversational', 'professional', 'native'}
SKILL_CATEGORIES = {'technical', 'soft', 'other'}


def _month(value) -> date | None:
    m = re.fullmatch(r'\s*(\d{4})-(\d{2})(?:-\d{2})?\s*', str(value or ''))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        return None


def _active(items):
    """Yield (index, item) for items the user kept."""
    for i, item in enumerate(items or []):
        if isinstance(item, dict) and not item.get('_excluded'):
            yield i, item


def validate(data: dict) -> dict:
    """Return {'section.index.field': message}. Empty dict means the data can be applied."""
    errors = {}
    if not (data.get('personal') or {}).get('full_name', '').strip():
        errors['personal.0.full_name'] = 'Required'
    for section, fields in REQUIRED.items():
        for i, item in _active(data.get(section)):
            for f in fields:
                val = item.get(f)
                if f.endswith('_date'):
                    if not _month(val):
                        errors[f'{section}.{i}.{f}'] = 'Required' if not val else 'Invalid date'
                elif not str(val or '').strip():
                    errors[f'{section}.{i}.{f}'] = 'Required'
            if section in ('experiences', 'educations', 'projects') and item.get('end_date'):
                end, start = _month(item['end_date']), _month(item.get('start_date'))
                if not end:
                    errors[f'{section}.{i}.end_date'] = 'Invalid date'
                elif start and end < start:
                    errors[f'{section}.{i}.end_date'] = 'End is before start'
    return errors


@transaction.atomic
def build_resume(user, data: dict, language: str = 'en') -> Resume:
    """Create the Resume. Call validate() first. Source documents must belong to `user`."""
    allowed = {d.pk: d for d in SourceDocument.objects.filter(user=user)}

    def prov(item):
        for sid in item.get('_sources') or []:
            if sid in allowed:
                return {'origin': 'document', 'source': allowed[sid]}
        return {'origin': 'manual'}

    p = data.get('personal') or {}
    full_name = p['full_name'].strip()
    target = (data.get('target_job_title') or '').strip()[:120]
    title = (data.get('title') or '').strip() or f"{full_name} – {target}".strip(' –') or 'My Resume'
    resume = Resume.objects.create(
        user=user, title=title[:120], target_job_title=target,
        language=language if language in (Resume.LANG_EN, Resume.LANG_AR) else Resume.LANG_EN,
    )
    PersonalInfo.objects.create(
        resume=resume, full_name=full_name[:120],
        headline=(p.get('headline') or '')[:160], summary=p.get('summary') or '',
        email=(p.get('email') or '')[:254], phone=(p.get('phone') or '')[:30],
        location=(p.get('location') or '')[:120], website=(p.get('website') or '')[:200],
    )
    for i, e in _active(data.get('experiences')):
        WorkExperience.objects.create(
            resume=resume, company=e['company'][:120], position=e['position'][:120],
            location=(e.get('location') or '')[:100], start_date=_month(e['start_date']),
            end_date=None if e.get('is_current') else _month(e.get('end_date')),
            is_current=bool(e.get('is_current')), description=e.get('description') or '', order=i, **prov(e),
        )
    for i, e in _active(data.get('educations')):
        Education.objects.create(
            resume=resume, institution=e['institution'][:150], degree=e['degree'][:100],
            field=(e.get('field') or '')[:100], start_date=_month(e['start_date']),
            end_date=_month(e.get('end_date')), grade=(e.get('grade') or '')[:30],
            description=e.get('description') or '', order=i, **prov(e),
        )
    for i, e in _active(data.get('certifications')):
        Certification.objects.create(
            resume=resume, name=e['name'][:150], issuer=e['issuer'][:120],
            issue_date=_month(e['issue_date']), expiry_date=_month(e.get('expiry_date')),
            credential_url=(e.get('credential_url') or '')[:200], order=i, **prov(e),
        )
    for i, e in _active(data.get('projects')):
        Project.objects.create(
            resume=resume, name=e['name'][:150], role=(e.get('role') or '')[:100],
            url=(e.get('url') or '')[:200], description=e.get('description') or '',
            start_date=_month(e.get('start_date')), end_date=_month(e.get('end_date')), order=i, **prov(e),
        )
    for i, e in _active(data.get('skills')):
        cat = e.get('category') if e.get('category') in SKILL_CATEGORIES else 'technical'
        try:
            level = max(1, min(5, int(e.get('level', 3))))
        except (TypeError, ValueError):
            level = 3
        Skill.objects.create(resume=resume, name=e['name'][:80], category=cat, level=level, order=i, **prov(e))
    for i, e in _active(data.get('languages')):
        lvl = e.get('level') if e.get('level') in LANGUAGE_LEVELS else 'professional'
        Language.objects.create(resume=resume, name=e['name'][:60], level=lvl, order=i, **prov(e))
    platforms = dict(SocialLink.PLATFORM_CHOICES)
    for i, e in _active(data.get('social_links')):
        plat = e.get('platform') if e.get('platform') in platforms else 'other'
        SocialLink.objects.create(resume=resume, platform=plat, url=e['url'][:200], order=i)

    used = {sid for sec in REQUIRED for _, e in _active(data.get(sec)) for sid in (e.get('_sources') or [])}
    used |= {sid for sids in (data.get('personal_sources') or {}).values() for sid in sids}
    SourceDocument.objects.filter(user=user, pk__in=used & set(allowed)).update(
        resume=resume, status=SourceDocument.STATUS_APPLIED,
    )
    return resume
