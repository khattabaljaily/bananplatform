from django import template

from apps.core import languages

register = template.Library()


@register.filter
def lang_dir(code):
    """'rtl' or 'ltr' for a job's output language: {{ job.output_lang|lang_dir }}."""
    return languages.direction(code)
