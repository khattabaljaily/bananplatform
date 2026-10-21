"""Smart design controls: manual changes, free shuffle, AI pick, and fit-to-one-page."""
import json
import secrets
from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.utils.translation import gettext as _
from django.utils.translation import override as translation_override
from django.views.decorators.http import require_POST
from weasyprint import HTML

from .. import design as D
from .. import ratelimit
from .. import services
from ..models import PersonalInfo
from .ai import ai_endpoint
from .export import _make_url_fetcher
from .helpers import _SITE_QR_B64, _active_resume_templates, _owned_resume, _resume_render_context, _resume_photo_src_for_pdf


def _smart_template():
    return next((t for t in _active_resume_templates() if t.template_file == 'engine.html'), None)


def _public(resume) -> dict:
    """The resolved design in a form the page can use (option names only)."""
    resolved = D.resolve(resume, PersonalInfo.objects.filter(resume=resume).first())
    return {k: resolved[k] for k in D.OPTIONS} | resolved.get('custom', {}) | {'category': resolved['category']}


def count_pages(request, resume, density: str) -> int:
    """Render the resume to PDF in memory with `density` (not saved) and return the page count."""
    template = _smart_template()
    saved = resume.design
    resume.design = {**(saved or {}), 'density': density}
    try:
        context = _resume_render_context(resume, template)
        context.update({
            'for_pdf': True, 'site_qr': _SITE_QR_B64,
            'personal_photo_src': _resume_photo_src_for_pdf(resume),
        })
        with translation_override(resume.language or 'en'):
            html = render_to_string('cv_builder/pdf_templates/engine.html', context, request=request)
        doc = HTML(string=html, base_url=request.build_absolute_uri('/'), url_fetcher=_make_url_fetcher()).render()
        return len(doc.pages)
    finally:
        resume.design = saved


def _save(resume, design: dict):
    resume.design = design
    resume.save(update_fields=['design', 'updated_at'])


@login_required
@require_POST
def design_update(request, pk):
    """Apply manual choices, e.g. {"palette": "plum", "layout": "single"}. Unknown values are ignored."""
    resume = _owned_resume(request, pk)
    try:
        changes = D.clean(json.loads(request.body).get('changes'))
    except (ValueError, AttributeError):
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    if not changes:
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    merged = {**_public_saved(resume), **changes}
    if 'palette' in changes and not any(k in changes for k in D.CUSTOM_KEYS):
        merged = {k: v for k, v in merged.items() if k not in D.CUSTOM_KEYS}      # picking a swatch drops the custom colours
    _save(resume, merged)
    return JsonResponse({'ok': True, 'design': _public(resume)})


def _public_saved(resume) -> dict:
    """Current effective choices, so a partial change keeps the rest of the look stable."""
    return {k: v for k, v in _public(resume).items() if k in D.OPTIONS or k in D.CUSTOM_KEYS}


@login_required
@require_POST
def design_shuffle(request, pk):
    """A new random-but-professional design for this person's profession (free)."""
    resume = _owned_resume(request, pk)
    category = _public(resume)['category']
    keep = {}
    try:
        pinned = json.loads(request.body or b'{}').get('keep') or []
        current = _public_saved(resume)
        keep = {k: current[k] for k in pinned if k in current}
    except (ValueError, AttributeError):
        pass
    current = _public_saved(resume)
    for _attempt in range(5):   # make sure the shuffle actually changes the look
        new = D.random_design(secrets.token_hex(4), category, keep=keep)
        if new != current:
            break
    _save(resume, new)
    return JsonResponse({'ok': True, 'design': _public(resume)})


@ai_endpoint('design_ai')
def design_ai(request, pk):
    """Let the AI art director pick the design (3 points; refunded automatically on failure)."""
    resume = _owned_resume(request, pk)
    info = PersonalInfo.objects.filter(resume=resume).first()
    starts = [e.start_date for e in resume.experiences.all() if e.start_date]
    years = max(0, date.today().year - min(starts).year) if starts else None
    options = {k: list(v) for k, v in D.OPTIONS.items() if k not in ('density', 'photo')}  # never hide the user's photo
    result = services.pick_design(resume.target_job_title or resume.title, info.headline if info else '', years,
                                  resume.language, options)
    if not result['ok']:
        return JsonResponse({'ok': False, 'error': result.get('error')})
    choice = D.parse_ai_choice(result['content'])
    if len(choice) < 4:
        return JsonResponse({'ok': False, 'error': _('Could not understand the AI response. Please try again.')})
    _save(resume, {**_public_saved(resume), **choice})
    return JsonResponse({'ok': True, 'design': _public(resume)})


@login_required
@require_POST
def design_fit(request, pk):
    """Pick the roomiest density that fits everything on ONE page (renders up to 3 times)."""
    resume = _owned_resume(request, pk)
    if not _smart_template():
        return JsonResponse({'ok': False}, status=400)
    if not ratelimit.allowed(request.user, 'fit', 20):
        return ratelimit.too_many_json()
    pages = None
    for density in D.DENSITY_ORDER:
        pages = count_pages(request, resume, density)
        if pages == 1:
            _save(resume, {**_public_saved(resume), 'density': density})
            return JsonResponse({'ok': True, 'fits': True, 'density': density, 'design': _public(resume)})
    _save(resume, {**_public_saved(resume), 'density': 'normal'})
    return JsonResponse({'ok': True, 'fits': False, 'pages': pages, 'design': _public(resume)})
