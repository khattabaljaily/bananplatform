import re
import html as html_lib

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


_BOLD_RE    = re.compile(r'\*\*(.+?)\*\*', re.DOTALL)
_ITALIC_RE  = re.compile(r'\*(.+?)\*',   re.DOTALL)
_H3_RE      = re.compile(r'^#{3,} (.+)$', re.MULTILINE)
_H2_RE      = re.compile(r'^## (.+)$',    re.MULTILINE)
_H1_RE      = re.compile(r'^# (.+)$',     re.MULTILINE)
_HR_RE      = re.compile(r'^-{3,}$',      re.MULTILINE)


def _markdown_to_html(text: str) -> str:
    """Convert common AI markdown patterns to safe HTML."""
    # Escape HTML entities first (prevent XSS)
    text = html_lib.escape(text)

    # Headers (must come before bold/italic)
    text = _H3_RE.sub(r'<h4 class="contract-h4">\1</h4>', text)
    text = _H2_RE.sub(r'<h3 class="contract-h3">\1</h3>', text)
    text = _H1_RE.sub(r'<h2 class="contract-h2">\1</h2>', text)

    # Horizontal rule
    text = _HR_RE.sub('<hr class="contract-hr">', text)

    # Bold / italic
    text = _BOLD_RE.sub(r'<strong>\1</strong>', text)
    text = _ITALIC_RE.sub(r'<em>\1</em>', text)

    # Paragraphs: split on blank lines, wrap non-block lines in <p>
    block_tags = ('<h2', '<h3', '<h4', '<hr', '<p', '</p')
    parts = re.split(r'\n{2,}', text)
    html_parts = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if any(part.startswith(t) for t in block_tags):
            html_parts.append(part)
        else:
            # Convert single newlines inside paragraph to <br>
            inner = part.replace('\n', '<br>\n')
            html_parts.append(f'<p class="contract-p">{inner}</p>')

    return '\n'.join(html_parts)


@register.filter(name='render_contract', is_safe=True)
def render_contract(value):
    """Render AI-generated contract text (may contain markdown) to styled HTML."""
    if not value:
        return ''
    return mark_safe(_markdown_to_html(str(value)))
