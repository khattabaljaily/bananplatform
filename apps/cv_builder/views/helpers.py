import re
import base64
import io
import logging
import mimetypes
from django.utils.translation import gettext as _
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from .. import design as resume_design
from ..models import PersonalInfo, Resume, ResumeTemplate


logger = logging.getLogger(__name__)


# ── Credits helper ────────────────────────────────────────────────────────────

def _deduct_credits(request, service_key: str):
    """
    Check balance and deduct credits for an AI service call.
    Returns None on success (or if user is exempt / in free period).
    Returns a 402 JsonResponse if the user cannot afford the cost.
    Sets request._credits_charged to the amount actually deducted (0 if none).
    """
    request._credits_charged = 0
    try:
        from apps.credits.utils import check_and_deduct, get_or_create_credits
        free = request.user.is_superuser or get_or_create_credits(request.user).is_free_now
        r = check_and_deduct(request.user, service_key)
        if not r['ok']:
            from apps.credits.utils import credit_error_response
            return credit_error_response(r)
        if not free:
            request._credits_charged = r['cost']
        return None
    except Exception:
        # Fail CLOSED: if the credits system is broken we must not hand out free AI calls.
        logger.exception('Credits check failed; refusing the AI call')
        return JsonResponse({'ok': False, 'error': _('Something went wrong. Please try again.')}, status=503)


def _topup_credits(request, service_key: str):
    """
    The work turned out to need a pricier service than the one charged up front (e.g. a PDF that is really a scan):
    charge the difference. Returns None on success, or a 402 JsonResponse when the user cannot afford it
    (the caller returns it; the decorator then refunds what was already charged).
    """
    try:
        from apps.credits.utils import get_or_create_credits, get_service_cost
        credits = get_or_create_credits(request.user)
        if request.user.is_superuser or credits.is_free_now:
            return None
        charged = getattr(request, '_credits_charged', 0)
        diff = get_service_cost(service_key) - charged
        if diff <= 0:
            return None
        if credits.balance < diff:
            return JsonResponse({'ok': False, 'error_code': 'insufficient_credits',
                                 'cost': get_service_cost(service_key), 'balance': credits.balance}, status=402)
        credits.deduct(diff, service_key=service_key, description=f'AI service: {service_key} (upgrade)')
        request._credits_charged = charged + diff
    except Exception:
        logger.exception('Credits top-up failed; refusing')
        return JsonResponse({'ok': False, 'error': _('Something went wrong. Please try again.')}, status=503)
    return None


def _refund_credits(request, service_key: str):
    charged = getattr(request, '_credits_charged', 0)
    if not charged:
        return
    try:
        from apps.credits.utils import refund_service
        refund_service(request.user, service_key, charged)
        request._credits_charged = 0
    except Exception:
        logger.exception('Failed to refund %s credits for %s', charged, service_key)



def _build_site_qr_b64():
    try:
        import qrcode
        buf = io.BytesIO()
        qrcode.make('https://enjazplatform.com').save(buf, format='PNG')
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ''

_SITE_QR_B64 = _build_site_qr_b64()


DEFAULT_TEMPLATE_DEFINITIONS = [
    {
        'name': 'Smart Design',
        'slug': 'smart',
        'description': 'A design generated for your profession: colors, fonts and layout adapt to you. Reshuffle anytime.',
        'template_file': 'engine.html',
        'is_active': True,
        'order': 0,
    },
    {
        'name': 'Modern',
        'slug': 'modern',
        'description': 'A clean, modern resume with a strong hierarchy and ATS-friendly layout.',
        'template_file': 'modern.html',
        'is_active': True,
        'order': 1,
    },
    {
        'name': 'Executive',
        'slug': 'executive',
        'description': 'A polished executive layout with a structured side panel and ATS-friendly content flow.',
        'template_file': 'executive.html',
        'is_active': True,
        'order': 2,
    },
    {
        'name': 'Classic',
        'slug': 'classic',
        'description': 'Traditional layout with photo, narrow section-label column on the left, and progress-bar skills.',
        'template_file': 'classic.html',
        'is_active': True,
        'order': 3,
    },
    {
        'name': 'Clean',
        'slug': 'clean',
        'description': 'Bordered header box, bulleted list sections, and progress-bar skills. Crisp and minimal.',
        'template_file': 'clean.html',
        'is_active': True,
        'order': 4,
    },
    {
        'name': 'Sidebar',
        'slug': 'sidebar',
        'description': 'Photo float with definition-list layout: section labels on the left, content on the right.',
        'template_file': 'sidebar.html',
        'is_active': True,
        'order': 5,
    },
    {
        'name': 'Timeline',
        'slug': 'timeline',
        'description': 'Centered header with single-column timeline design and star-rated languages.',
        'template_file': 'timeline.html',
        'is_active': True,
        'order': 6,
    },
]


def _owned_resume(request, pk):
    return get_object_or_404(Resume, pk=pk, user=request.user)


def _is_ajax_request(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _ensure_default_resume_templates():
    created_templates = []
    for template_data in DEFAULT_TEMPLATE_DEFINITIONS:
        template, _ = ResumeTemplate.objects.get_or_create(
            slug=template_data['slug'],
            defaults={k: v for k, v in template_data.items() if k != 'slug'},
        )
        changed = False
        for field, value in template_data.items():
            if getattr(template, field) != value:
                setattr(template, field, value)
                changed = True
        if changed:
            template.save()
        created_templates.append(template)
    return created_templates


def _active_resume_templates():
    _ensure_default_resume_templates()
    return ResumeTemplate.objects.filter(is_active=True).order_by('order', 'pk')


def _resume_render_context(resume, selected_template=None):
    personal = PersonalInfo.objects.filter(resume=resume).first()
    return {
        'resume': resume,
        'template': selected_template or resume.template,
        'design': resume_design.resolve(resume, personal),
        'personal': personal,
        'experiences': resume.experiences.all(),
        'educations': resume.educations.all(),
        'skills': resume.skills.all(),
        'certifications': resume.certifications.all(),
        'languages': resume.languages.all(),
        'projects': resume.projects.all(),
        'social_links': resume.social_links.all(),
    }


def _resume_photo_src_for_pdf(resume):
    personal = PersonalInfo.objects.filter(resume=resume).only('photo').first()
    if not personal or not personal.photo:
        return ''

    try:
        photo_path = personal.photo.path
        with open(photo_path, 'rb') as f:
            content = f.read()
        mime, _ = mimetypes.guess_type(photo_path)
        mime = mime or 'image/jpeg'
        encoded = base64.b64encode(content).decode('ascii')
        return f'data:{mime};base64,{encoded}'
    except Exception:
        try:
            return personal.photo.url
        except Exception:
            return ''


def _resume_text(resume):
    parts = []
    try:
        pi = resume.personal_info
        parts.append(f"Name: {pi.full_name}")
        parts.append(f"Headline: {pi.headline}")
        if pi.summary:
            parts.append(f"Summary: {pi.summary}")
    except PersonalInfo.DoesNotExist:
        pass
    parts.append("\n--- EXPERIENCE ---")
    for exp in resume.experiences.all():
        end = 'Present' if exp.is_current else str(exp.end_date)
        parts.append(f"{exp.position} at {exp.company} ({exp.start_date} - {end})")
        if exp.description:
            parts.append(exp.description)
    parts.append("\n--- EDUCATION ---")
    for edu in resume.educations.all():
        parts.append(f"{edu.degree} in {edu.field} - {edu.institution} ({edu.end_date})")
    parts.append("\n--- SKILLS ---")
    parts.append(', '.join(s.name for s in resume.skills.all()))
    parts.append("\n--- CERTIFICATIONS ---")
    for cert in resume.certifications.all():
        parts.append(f"{cert.name} - {cert.issuer} ({cert.issue_date})")
    return '\n'.join(parts)


_PAGE_MARGIN_RE = re.compile(r'@page[^{}]*\{[^}]*?\bmargin:\s*([^;}]+)', re.S)


def with_screen_page_margins(html: str) -> str:
    """
    The resume templates get their white space from `@page { margin: ... }`, which only exists in print/PDF. When the
    same document is shown on screen (live preview, template preview) the content touched the frame edges, so apply the
    template's own page margin as padding for screen only. The PDF is unaffected.
    """
    m = _PAGE_MARGIN_RE.search(html)
    if not m:
        return html
    margin = ' '.join(m.group(1).split())
    if not margin or not re.search(r'[1-9]', margin):          # "0" / "0 0" means a full-bleed design
        return html
    css = f'<style>@media screen{{body{{box-sizing:border-box;padding:{margin}}}}}</style>'
    return html.replace('</head>', css + '</head>', 1) if '</head>' in html else css + html
