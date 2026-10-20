from django import template
from django.urls import reverse

from ..views.live import preview_template_for

register = template.Library()


@register.inclusion_tag('cv_builder/editor/_live_preview.html', takes_context=True)
def live_preview(context, resume, section):
    tpl = preview_template_for(resume)
    return {
        'resume': resume,
        'section': section,
        'template': tpl,
        'document_url': reverse('cv_builder:preview_resume_document', args=[resume.pk, tpl.pk]) if tpl else '',
        'live_url': reverse('cv_builder:preview_live', args=[resume.pk]),
        'full_url': reverse('cv_builder:preview_resume', args=[resume.pk]),
        'request': context.get('request'),
    }


@register.filter
def safe_json(value):
    """JSON for use inside a <script> block (escapes </script> and HTML-significant characters)."""
    import json
    from django.utils.safestring import mark_safe
    text = json.dumps(value).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return mark_safe(text)
